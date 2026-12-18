/* Vercel build step (no dependencies). If SUPABASE_URL and SUPABASE_ANON_KEY exist as environment variables,
   they are written into cloud-config.js. If not, the committed placeholder file is left untouched. */
const fs = require("fs"), path = require("path");
const url = process.env.SUPABASE_URL, key = process.env.SUPABASE_ANON_KEY;
if (/service_role/i.test(String(key || "")) || (key && key.split(".").length === 3 &&
    (() => { try { return JSON.parse(Buffer.from(key.split(".")[1], "base64").toString()).role === "service_role"; } catch (e) { return false; } })())) {
  console.error("REFUSING: SUPABASE_ANON_KEY looks like a service_role key. Use the anon/public key."); process.exit(1);
}
if (url && key) {
  const out = `window.CLOUD_CONFIG = ${JSON.stringify({ SUPABASE_URL: url.replace(/\/+$/, ""), SUPABASE_ANON_KEY: key, BUCKET: process.env.SUPABASE_BUCKET || "survey-files" }, null, 2)};\n`;
  fs.writeFileSync(path.join(__dirname, "..", "cloud-config.js"), out);
  console.log("cloud-config.js generated from environment variables");
} else console.log("SUPABASE_URL / SUPABASE_ANON_KEY not set – keeping committed cloud-config.js");
