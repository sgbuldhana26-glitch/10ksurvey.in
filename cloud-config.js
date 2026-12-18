/* Cloud configuration – PUBLIC values only (the anon key is designed to be public; Row Level Security protects the data).
   Replace the two placeholders, OR set SUPABASE_URL / SUPABASE_ANON_KEY as Vercel environment variables
   (scripts/gen-config.js rewrites this file at build time). NEVER put the service_role key here. */
window.CLOUD_CONFIG = {
  SUPABASE_URL: "https://YOUR-PROJECT-REF.supabase.co",
  SUPABASE_ANON_KEY: "YOUR-SUPABASE-ANON-KEY",
  BUCKET: "survey-files"
};
