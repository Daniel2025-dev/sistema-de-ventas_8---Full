-- Repair legacy local image paths imported from the original desktop system.
-- Existing web URLs are preserved, including custom images from other stores.
update inventario
set image_path = case
    when trim(cast(codigo_barras as text)) = '765066740979'
      or trim(cast(codigo as text)) = '765066740979'
      then 'https://yciucmzuynmzgctrdaik.supabase.co/storage/v1/object/public/imagenes/productos/catalogo/765066740979.png'
    when trim(cast(codigo_barras as text)) = '7804608220098'
      or trim(cast(codigo as text)) = '7804608220098'
      then 'https://yciucmzuynmzgctrdaik.supabase.co/storage/v1/object/public/imagenes/productos/catalogo/7804608220098.png'
    when trim(cast(codigo_barras as text)) = '7804608224430'
      or trim(cast(codigo as text)) = '7804608224430'
      then 'https://yciucmzuynmzgctrdaik.supabase.co/storage/v1/object/public/imagenes/productos/catalogo/7804608224430.png'
    else image_path
end
where coalesce(trim(image_path), '') !~* '^https?://'
  and (
    trim(cast(codigo_barras as text)) in ('765066740979', '7804608220098', '7804608224430')
    or trim(cast(codigo as text)) in ('765066740979', '7804608220098', '7804608224430')
  );
