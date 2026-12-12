-- Run as INV_DATA against a seeded APEX test deployment. Fixture changes roll back.
whenever sqlerror exit failure rollback
set serveroutput on
declare
  v_test varchar2(32):=lower(rawtohex(sys_guid()));
  v_other varchar2(32):=lower(rawtohex(sys_guid()));
  v_session number; v_version number; v_state number; v_count number;
  v_first varchar2(64); v_second varchar2(64); v_effective varchar2(2000); v_original varchar2(2000);
  v_payload clob;
  procedure expect_error(p_code number,p_test varchar2,p_field varchar2,p_decision varchar2,
                         p_value varchar2 default null,p_reason varchar2 default null) is
  begin
    inv_ui.review_direct(p_test,p_field,p_decision,p_value,p_reason);
    raise_application_error(-20120,'Invalid or duplicate review was accepted');
  exception when others then if sqlcode<>p_code then raise; end if;
  end;
begin
  expect_error(-20003,v_test,'unavailable','APPROVE');
  apex_session.create_session(100,1,'INVOICE_ADMIN');
  v_session:=apex_application.g_instance;
  select min(version_id) into v_version from
    (select version_id from inv_field group by version_id having count(*)>=2);
  select min(field_key),max(field_key) into v_first,v_second from inv_field where version_id=v_version;
  select json_array(
    json_object('key' value v_first,'status' value 'found','method' value 'genai','original' value 'QA-RAW','normalized' value 'QA-SUGGESTION'),
    json_object('key' value v_second,'status' value 'invalid','method' value 'native','original' value 'QA-INVALID') returning clob)
    into v_payload from dual;
  insert into inv_pdf_test(test_id,actor,version_id,filename,state,result_json)
    values(v_test,'INVOICE_ADMIN',v_version,'Direct review fixture.pdf','DONE',v_payload);
  insert into inv_pdf_test(test_id,actor,version_id,filename,state,result_json)
    values(v_other,'QA_OTHER',v_version,'Other owner fixture.pdf','DONE',v_payload);
  expect_error(-20007,v_other,v_first,'APPROVE');
  expect_error(-20007,v_test,'unavailable','APPROVE');
  expect_error(-20006,v_test,v_second,'APPROVE');
  expect_error(-20006,v_test,v_second,'CORRECT','QA-CORRECTED',' ');
  expect_error(-20006,v_test,v_second,'CORRECT','QA-CORRECTED',chr(10)||chr(9));
  select needs_review into v_state from inv_v_tests where test_id=v_test;
  if v_state<>1 then raise_application_error(-20121,'Pending execution was not flagged'); end if;

  inv_ui.review_direct(v_test,v_first,'APPROVE','FORGED VALUE',null);
  expect_error(-20007,v_test,v_first,'CORRECT','QA-STALE','Stale review');
  select effective_value,original_text into v_effective,v_original from inv_v_test_fields
   where test_id=v_test and field_key=v_first and review_state='APROBADO';
  if v_effective<>'QA-SUGGESTION' or v_original<>'QA-RAW' then
    raise_application_error(-20122,'Approval failed to retain the original and use the server-side suggestion');
  end if;
  select needs_review into v_state from inv_v_tests where test_id=v_test;
  if v_state<>1 then raise_application_error(-20123,'A second pending field was lost'); end if;
  update inv_pdf_test set history_hidden_at=systimestamp where test_id=v_test;
  expect_error(-20007,v_test,v_second,'CORRECT','QA-CORRECTED','Hidden execution');
  update inv_pdf_test set history_hidden_at=null where test_id=v_test;

  inv_ui.review_direct(v_test,v_second,'CORRECT',' QA-CORRECTED ','  QA reason  ');
  select effective_value,original_text into v_effective,v_original from inv_v_test_fields
   where test_id=v_test and field_key=v_second and review_state='APROBADO';
  select needs_review into v_state from inv_v_tests where test_id=v_test;
  select count(*) into v_count from inv_direct_review where test_id=v_test and actor='INVOICE_ADMIN' and
    ((decision='APPROVE' and reason is null) or (decision='CORRECT' and reason='QA reason'));
  if v_effective<>'QA-CORRECTED' or v_original<>'QA-INVALID' or v_state<>0 or v_count<>2 then
    raise_application_error(-20124,'Correction, audit, or history completion is incorrect');
  end if;
  rollback;
  apex_session.delete_session(v_session);
  dbms_output.put_line('PASS: approve, correct, original value, completion, role, owner, hidden rows and stale writes.');
exception when others then
  rollback;
  if v_session is not null then apex_session.delete_session(v_session); end if;
  raise;
end;
/
