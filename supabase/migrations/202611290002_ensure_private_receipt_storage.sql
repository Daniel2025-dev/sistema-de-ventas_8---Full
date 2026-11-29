-- Keep generated sales receipts private. The server publishes each PDF through
-- a short-lived signed URL, so no tenant can enumerate another store's files.
insert into storage.buckets (id, name, public)
values ('comprobantes', 'comprobantes', false)
on conflict (id) do update
set public = false;
