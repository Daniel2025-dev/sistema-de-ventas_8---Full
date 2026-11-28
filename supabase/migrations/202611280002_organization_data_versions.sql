-- Cross-session cache invalidation for every tenant-owned operational table.
create table if not exists public.organization_data_versions (
    organization_id uuid primary key references public.organizations(id) on delete cascade,
    version bigint not null default 1,
    updated_at timestamptz not null default now()
);

insert into public.organization_data_versions (organization_id)
select id from public.organizations
on conflict (organization_id) do nothing;

alter table public.organization_data_versions enable row level security;

drop policy if exists organization_data_versions_authenticated on public.organization_data_versions;
create policy organization_data_versions_authenticated
on public.organization_data_versions for select to authenticated
using (
    exists (
        select 1 from public.organization_memberships membership
        where membership.organization_id=organization_data_versions.organization_id
          and membership.auth_user_id=auth.uid()
          and membership.status='active'
    )
);

drop policy if exists organization_data_versions_app on public.organization_data_versions;
create policy organization_data_versions_app
on public.organization_data_versions for select to pos_app
using (private.can_access_organization(organization_id));

grant select on public.organization_data_versions to authenticated, pos_app;

create or replace function private.bump_organization_data_version()
returns trigger
language plpgsql
security definer
set search_path=public, pg_temp
as $$
declare
    target_organization uuid;
begin
    if tg_op = 'DELETE' then
        target_organization := old.organization_id;
    else
        target_organization := new.organization_id;
    end if;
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

revoke all on function private.bump_organization_data_version() from public;

do $$
declare
    table_name text;
begin
    foreach table_name in array array[
        'empresa', 'categorias', 'sucursal', 'impuestos', 'moneda',
        'clientes', 'proveedores', 'inventario', 'caja', 'ventas',
        'cotizaciones', 'pedidos', 'gastos', 'usuarios'
    ]
    loop
        execute format('drop trigger if exists bump_organization_data_version on public.%I', table_name);
        execute format(
            'create trigger bump_organization_data_version after insert or update or delete on public.%I for each row execute function private.bump_organization_data_version()',
            table_name
        );
    end loop;
end;
$$;
