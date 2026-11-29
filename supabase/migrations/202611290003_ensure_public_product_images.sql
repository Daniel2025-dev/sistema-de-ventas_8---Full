-- Product and company images are public assets. Writes remain server-only and
-- object names are namespaced by organization in the application.
insert into storage.buckets (id, name, public)
values ('imagenes', 'imagenes', true)
on conflict (id) do update
set public = true;
