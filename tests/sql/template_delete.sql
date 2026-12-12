-- Run in INV_DATA with access to the seeded APEX workspace. Changes roll back.
whenever sqlerror exit failure rollback
set serveroutput on
declare
  v_suffix varchar2(32):=lower(rawtohex(sys_guid()));
  v_test varchar2(32):=lower(rawtohex(sys_guid()));
  v_version number; v_unused number; v_used number; v_session number;
  v_doc json_object_t; v_template clob;
  v_prefix inv_route.prefix%type; v_batch number; v_generation number; v_result clob; v_count number;
  v_pdf blob; v_upload varchar2(32);
  procedure expect_failure(p_id number,p_code number) is
  begin
    inv_ui.delete_template(p_id);
    raise_application_error(-20126,'Unauthorized or stale deletion was accepted');
  exception when others then if sqlcode<>p_code then raise; end if;
  end;
  procedure check_count(p_value number,p_expected number,p_label varchar2) is
  begin
    if p_value<>p_expected or p_value is null then raise_application_error(-20125,p_label); end if;
  end;
begin
  expect_failure(0,-20003);
  apex_session.create_session(100,4,'INVOICE_ADMIN');
  v_session:=apex_application.g_instance;
  v_version:=inv_catalog.current_id();
  select definition into v_template from inv_template where version_id=v_version;
  v_doc:=json_object_t.parse(v_template);
  v_doc.put('name','Unused QA '||v_suffix);
  inv_catalog.save_template(v_doc.to_clob(),v_unused,null);
  v_doc.put('name','Used QA '||v_suffix);
  inv_catalog.save_template(v_doc.to_clob(),v_used,null);
  select prefix into v_prefix from inv_route where version_id=v_used;
  insert into inv_pdf_test(test_id,actor,version_id,filename,state)
    values(v_test,'INVOICE_ADMIN',v_used,'Historical template fixture.pdf','DONE');

  inv_ui.delete_template(v_unused);
  expect_failure(v_unused,-20011);
  select count(*) into v_count from inv_template where version_id=v_unused;
  check_count(v_count,0,'Unused template definition remains');
  select count(*) into v_count from inv_field where version_id=v_unused;
  check_count(v_count,0,'Unused template fields remain');
  inv_ui.delete_template(v_used);
  select count(*) into v_count from inv_v_templates where version_id=v_used;
  check_count(v_count,0,'Historical template remains available in Templates');
  select count(*) into v_count from inv_v_tests where test_id=v_test and template_name='Used QA '||v_suffix;
  check_count(v_count,1,'History lost the original template');
  select count(*) into v_count from inv_field where version_id=v_used;
  if v_count=0 then raise_application_error(-20125,'History lost its field definitions'); end if;
  inv_ingest.open_batch(v_prefix||'disabled.zip','fixture',null,v_batch,v_generation,v_result);
  if v_batch is not null then raise_application_error(-20125,'Deleted template still routes new files'); end if;
  v_pdf:=to_blob(utl_raw.cast_to_raw('%PDF-1.4'));
  begin
    inv_upload.test_pdf('Disabled template fixture.pdf',v_pdf,v_upload,v_prefix);
    raise_application_error(-20125,'Deleted template still accepts direct uploads');
  exception when others then if sqlcode<>-20011 then raise; end if;
  end;
  update inv_settings set object_base_url=null where id=1;
  begin
    inv_upload.test_pdf('No template fixture.pdf',v_pdf,v_upload,null);
    raise_application_error(-20125,'A direct upload started without a template');
  exception when others then if sqlcode<>-20011 then raise; end if;
  end;
  select templates_seeded into v_count from inv_settings where id=1;
  check_count(v_count,1,'Template initialization can run again after deletion');
  rollback;
  apex_session.delete_session(v_session);
  dbms_output.put_line('PASS: template deletion, archived history, inactive route and authorization.');
exception when others then
  rollback;
  if v_session is not null then apex_session.delete_session(v_session); end if;
  raise;
end;
/
