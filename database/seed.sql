declare
 v_id number; v_prefix inv_settings.source_prefix%type; v_billing varchar2(4000);
 v_new_id number; v_base inv_settings.object_base_url%type; v_seeded inv_settings.templates_seeded%type;
 v_definition clob; v_doc json_object_t;
begin
 merge into inv_target t using(select 'FACTURAS' k from dual) s on(t.target_key=s.k)
  when not matched then insert values(s.k,'Invoices');
 select source_prefix,object_base_url,templates_seeded into v_prefix,v_base,v_seeded from inv_settings where id=1 for update;
 v_billing:=v_prefix||'billing/';
 if lengthb(v_billing)>512 then raise_application_error(-20004,'The source root is too long for the Billing path.'); end if;
 select max(version_id) into v_id from inv_route where prefix=v_billing;
 if v_id is null and v_seeded=0 then
  select max(version_id) into v_id from inv_route where prefix=v_prefix;
  if v_id is null then
   v_doc:=json_object_t.parse(:catalog);
   v_doc.put('name','Billing');
   inv_catalog.save_template(v_doc.to_clob(),v_id,null);
  else
   update inv_route set prefix=v_billing where prefix=v_prefix;
   select definition into v_definition from inv_template where version_id=v_id;
   v_doc:=json_object_t.parse(v_definition);
   v_doc.put('name','Billing');
   inv_catalog.save_template(v_doc.to_clob(),v_new_id,v_id);
   v_id:=v_new_id;
  end if;
 end if;
 delete from inv_route where prefix=v_prefix or rowid in (
  select route_row from (
   select rowid route_row,row_number() over(partition by version_id
    order by case when prefix=v_billing then 0 else 1 end,length(prefix),prefix) route_position
    from inv_route where prefix<>v_prefix and substr(prefix,1,length(v_prefix))=v_prefix
  ) where route_position>1
 );
 if v_id is not null and v_base is not null then inv_catalog.ensure_prefix(v_id); end if;
 update inv_settings set templates_seeded=1 where id=1 and templates_seeded=0;
end;
/
