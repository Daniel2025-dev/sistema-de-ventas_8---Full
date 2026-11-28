-- Propagate role and module-permission changes to every active POS session.
drop trigger if exists bump_organization_data_version on public.roles;
create trigger bump_organization_data_version
after insert or update or delete on public.roles
for each row execute function private.bump_organization_data_version();

create or replace function private.bump_role_permission_data_version()
returns trigger
language plpgsql
security definer
set search_path=public, pg_temp
as $$
declare
    target_role_id bigint;
    target_organization uuid;
begin
    if tg_op = 'DELETE' then
        target_role_id := old.id_rol;
    else
        target_role_id := new.id_rol;
    end if;

    select organization_id into target_organization
    from public.roles
    where id=target_role_id;

    if target_organization is not null then
        insert into public.organization_data_versions (organization_id, version, updated_at)
        values (target_organization, 1, now())
        on conflict (organization_id) do update
        set version=public.organization_data_versions.version + 1,
            updated_at=excluded.updated_at;
    end if;

    if tg_op = 'DELETE' then
        return old;
    end if;
    return new;
end;
$$;

revoke all on function private.bump_role_permission_data_version() from public;

drop trigger if exists bump_role_permission_data_version on public.permisos_rol;
create trigger bump_role_permission_data_version
after insert or update or delete on public.permisos_rol
for each row execute function private.bump_role_permission_data_version();
