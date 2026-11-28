-- External order identifiers commonly contain letters and separators
-- (for example PRUEBA-001). Keep existing numeric values as text.
alter table public.pedidos
alter column numero_pedido type text
using numero_pedido::text;
