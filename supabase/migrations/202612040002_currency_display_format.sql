begin;

alter table public.moneda
    add column if not exists decimales integer not null default 0;

alter table public.moneda
    drop constraint if exists moneda_decimales_check;

alter table public.moneda
    add constraint moneda_decimales_check check (decimales between 0 and 4);

-- Existing stores use Chilean pesos in this installation.
update public.moneda set decimales=0 where decimales is null;

commit;
