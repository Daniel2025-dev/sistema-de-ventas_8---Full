-- Persist cash received and change so every session, report and reprinted
-- receipt uses the original payment values for its own organization.
alter table sale_operations
    add column if not exists amount_received numeric(14,2) not null default 0,
    add column if not exists change_due numeric(14,2) not null default 0;

update sale_operations
set amount_received = total
where amount_received = 0 and total > 0;

alter table sale_operations
    drop constraint if exists sale_operations_amount_received_nonnegative,
    drop constraint if exists sale_operations_change_due_nonnegative;

alter table sale_operations
    add constraint sale_operations_amount_received_nonnegative check (amount_received >= 0),
    add constraint sale_operations_change_due_nonnegative check (change_due >= 0);
