-- =====================================================================
-- 10ksurvey.in  –  Supabase setup  (run ONCE in: Dashboard > SQL Editor)
-- Replace  YOUR_GOOGLE_EMAIL@gmail.com  below (line marked  <<< EDIT >>>)
-- Safe to re-run: every statement is idempotent.
-- =====================================================================

create extension if not exists pgcrypto;

-- ---------- 1. The one authorised account -----------------------------
create table if not exists public.app_owner (
  email text primary key check (email = lower(email))
);
alter table public.app_owner enable row level security;   -- no policies => nobody can read/write via API
insert into public.app_owner(email) values (lower('YOUR_GOOGLE_EMAIL@gmail.com'))   -- <<< EDIT >>>
on conflict do nothing;

create or replace function public.is_owner() returns boolean
language sql stable security definer set search_path = public, auth as $$
  select auth.uid() is not null
     and exists (select 1 from public.app_owner o where o.email = lower(coalesce(auth.jwt()->>'email','')));
$$;
revoke all on function public.is_owner() from public, anon;
grant execute on function public.is_owner() to authenticated;

-- Second lock: nobody except the owner's e-mail can even create a user.
create or replace function public.block_unauthorized_signup() returns trigger
language plpgsql security definer set search_path = public, auth as $$
begin
  if not exists (select 1 from public.app_owner where email = lower(coalesce(new.email,''))) then
    raise exception 'Sign-up is not allowed for this account';
  end if;
  return new;
end $$;
drop trigger if exists trg_block_unauthorized_signup on auth.users;
create trigger trg_block_unauthorized_signup before insert on auth.users
  for each row execute function public.block_unauthorized_signup();

-- ---------- 2. Synchronised records -----------------------------------
create sequence if not exists public.sync_rev_seq;

create table if not exists public.sync_records (
  owner      uuid    not null default auth.uid() references auth.users(id) on delete restrict,
  district   text    not null,
  store      text    not null,           -- w10k | history | gs_custom | ls_key | idb:<db>/<store>
  rkey       text    not null,           -- id / key of the record inside that store
  data       jsonb,                      -- the record itself (blob fields replaced by {"__blob":{...}})
  deleted    boolean not null default false,   -- tombstone (data is KEPT so it can be recovered)
  rev        bigint  not null default 0, -- server-assigned, strictly increasing
  client_ts  bigint  not null default 0, -- when the device last changed it (ms)
  device_id  text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (owner, district, store, rkey)
);
create index if not exists sync_records_pull_idx on public.sync_records(owner, district, rev);
create index if not exists sync_records_store_idx on public.sync_records(owner, district, store) where not deleted;

create or replace function public.sync_records_bump() returns trigger
language plpgsql security definer set search_path = public as $$   -- definer: the caller needs no direct sequence rights
begin new.rev := nextval('public.sync_rev_seq'); new.updated_at := now(); return new; end $$;
drop trigger if exists trg_sync_records_bump on public.sync_records;
create trigger trg_sync_records_bump before insert or update on public.sync_records
  for each row execute function public.sync_records_bump();

-- previous versions are kept (last 10 per record) => a conflict/overwrite can never destroy data
create table if not exists public.sync_record_versions (
  id bigserial primary key,
  owner uuid not null, district text not null, store text not null, rkey text not null,
  rev bigint, data jsonb, deleted boolean, client_ts bigint, device_id text,
  saved_at timestamptz not null default now()
);
create index if not exists sync_versions_idx on public.sync_record_versions(owner, district, store, rkey, id desc);
create or replace function public.sync_records_archive() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.sync_record_versions(owner,district,store,rkey,rev,data,deleted,client_ts,device_id)
  values (old.owner,old.district,old.store,old.rkey,old.rev,old.data,old.deleted,old.client_ts,old.device_id);
  delete from public.sync_record_versions v
   where v.owner=old.owner and v.district=old.district and v.store=old.store and v.rkey=old.rkey
     and v.id not in (select id from public.sync_record_versions
                       where owner=old.owner and district=old.district and store=old.store and rkey=old.rkey
                       order by id desc limit 10);
  return new;
end $$;
drop trigger if exists trg_sync_records_archive on public.sync_records;
create trigger trg_sync_records_archive before update on public.sync_records
  for each row when (old.data is distinct from new.data or old.deleted is distinct from new.deleted)
  execute function public.sync_records_archive();

-- files that live in Storage
create table if not exists public.sync_files (
  owner uuid not null default auth.uid(), district text not null,
  path text not null, store text, rkey text, field text,
  size bigint, mime text, sha256 text, uploaded_at timestamptz not null default now(),
  primary key (owner, path)
);

-- per-device heartbeat (shown on the dashboard)
create table if not exists public.sync_status (
  owner uuid not null default auth.uid(), district text not null, device_id text not null,
  last_sync_at timestamptz, pending int default 0, failed int default 0,
  last_error text, app_version text, updated_at timestamptz not null default now(),
  primary key (owner, district, device_id)
);

-- ---------- 3. Row Level Security -------------------------------------
do $$ declare t text; begin
  foreach t in array array['sync_records','sync_record_versions','sync_files','sync_status'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('drop policy if exists owner_all on public.%I', t);
    execute format('drop policy if exists owner_read on public.%I', t);
  end loop;
end $$;
create policy owner_all on public.sync_records         for all to authenticated using (owner = auth.uid() and public.is_owner()) with check (owner = auth.uid() and public.is_owner());
create policy owner_all on public.sync_files           for all to authenticated using (owner = auth.uid() and public.is_owner()) with check (owner = auth.uid() and public.is_owner());
create policy owner_all on public.sync_status          for all to authenticated using (owner = auth.uid() and public.is_owner()) with check (owner = auth.uid() and public.is_owner());
create policy owner_read on public.sync_record_versions for select to authenticated using (owner = auth.uid() and public.is_owner());
revoke all on public.sync_records, public.sync_record_versions, public.sync_files, public.sync_status from anon;

-- ---------- 4. Safe batch push with conflict detection ----------------
-- Runs as the caller (SECURITY INVOKER) so RLS still applies. owner is always auth.uid().
create or replace function public.sync_push(p_items jsonb) returns jsonb
language plpgsql security invoker set search_path = public as $$
declare it jsonb; cur public.sync_records; res jsonb := '[]'::jsonb; st text; r bigint;
begin
  if not public.is_owner() then raise exception 'not authorised'; end if;
  for it in select * from jsonb_array_elements(p_items) loop
    select * into cur from public.sync_records
     where owner=auth.uid() and district=it->>'district' and store=it->>'store' and rkey=it->>'rkey' for update;
    if not found then
      insert into public.sync_records(owner,district,store,rkey,data,deleted,client_ts,device_id)
      values (auth.uid(), it->>'district', it->>'store', it->>'rkey', it->'data',
              coalesce((it->>'deleted')::boolean,false), coalesce((it->>'client_ts')::bigint,0), it->>'device_id')
      returning rev into r;
      st := 'created';
    elsif cur.rev = coalesce((it->>'base_rev')::bigint,-1) then
      update public.sync_records set data=case when it ? 'data' then it->'data' else cur.data end, deleted=coalesce((it->>'deleted')::boolean,false),
             client_ts=coalesce((it->>'client_ts')::bigint,0), device_id=it->>'device_id'
       where owner=cur.owner and district=cur.district and store=cur.store and rkey=cur.rkey returning rev into r;
      st := 'updated';
    elsif (not (it ? 'data') or cur.data is not distinct from (it->'data')) and cur.deleted = coalesce((it->>'deleted')::boolean,false) then
      r := cur.rev; st := 'unchanged';                       -- duplicate push (retry) => no-op
    elsif cur.client_ts > coalesce((it->>'client_ts')::bigint,0) then
      r := cur.rev; st := 'conflict_cloud_newer';            -- cloud copy is newer: client keeps its copy as a conflict
    else
      update public.sync_records set data=case when it ? 'data' then it->'data' else cur.data end, deleted=coalesce((it->>'deleted')::boolean,false),
             client_ts=coalesce((it->>'client_ts')::bigint,0), device_id=it->>'device_id'
       where owner=cur.owner and district=cur.district and store=cur.store and rkey=cur.rkey returning rev into r;
      st := 'conflict_local_newer';                          -- old cloud copy archived by trigger
    end if;
    res := res || jsonb_build_object('district',it->>'district','store',it->>'store','rkey',it->>'rkey','status',st,'rev',r);
  end loop;
  return res;
end $$;
revoke all on function public.sync_push(jsonb) from public, anon;
grant execute on function public.sync_push(jsonb) to authenticated;

-- ---------- 5. Dashboard views (RLS applies: security_invoker) --------
create or replace view public.v_wells with (security_invoker = true) as
select owner, district, rkey as well_key,
       data->>'w_no' as well_no, data->>'w_sheet' as sheet_no, data->>'w_tal' as taluka,
       data->>'w_village' as village, data->>'w_date' as survey_date,
       data as record, client_ts, updated_at, rev
from public.sync_records where store='w10k' and not deleted;

create or replace view public.v_taluka_summary with (security_invoker = true) as
select owner, district, coalesce(nullif(taluka,''),'(none)') as taluka,
       count(*) as wells, count(distinct village) as villages
from public.v_wells group by owner, district, 3;

create or replace view public.v_village_summary with (security_invoker = true) as
select owner, district, coalesce(nullif(taluka,''),'(none)') as taluka, coalesce(nullif(village,''),'(none)') as village, count(*) as wells
from public.v_wells group by owner, district, 3, 4;

create or replace function public.storage_usage() returns table(district text, files bigint, bytes bigint)
language sql stable security invoker set search_path = public as $$
  select district, count(*), coalesce(sum(size),0)::bigint from public.sync_files where owner=auth.uid() group by district;
$$;
grant execute on function public.storage_usage() to authenticated;
grant select on public.v_wells, public.v_taluka_summary, public.v_village_summary to authenticated;

-- ---------- 6. Private file storage -----------------------------------
insert into storage.buckets (id, name, public, file_size_limit)
values ('survey-files', 'survey-files', false, 52428800)       -- private, 50 MB per file (free-plan maximum)
on conflict (id) do update set public = false;

drop policy if exists "owner read"   on storage.objects;
drop policy if exists "owner insert" on storage.objects;
drop policy if exists "owner update" on storage.objects;
drop policy if exists "owner delete" on storage.objects;
create policy "owner read"   on storage.objects for select to authenticated
  using (bucket_id='survey-files' and public.is_owner() and (storage.foldername(name))[1] = auth.uid()::text);
create policy "owner insert" on storage.objects for insert to authenticated
  with check (bucket_id='survey-files' and public.is_owner() and (storage.foldername(name))[1] = auth.uid()::text);
create policy "owner update" on storage.objects for update to authenticated
  using (bucket_id='survey-files' and public.is_owner() and (storage.foldername(name))[1] = auth.uid()::text);
create policy "owner delete" on storage.objects for delete to authenticated
  using (bucket_id='survey-files' and public.is_owner() and (storage.foldername(name))[1] = auth.uid()::text);
