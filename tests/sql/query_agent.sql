-- Run only in a disposable Oracle instance with the local proof_session context.
create view user_cloud_ai_profiles as select 'INV_QUERY_AGENT' profile_name,'ENABLED' status from dual
/
create package dbms_cloud_ai as
 fixture_answer varchar2(1000);
 observed_prompt clob;
 observed_attributes clob;
 reset_during_request boolean:=false;
 function generate(prompt clob,profile_name varchar2,action varchar2,attributes clob) return clob;
end;
/
create package body dbms_cloud_ai as
 procedure reset_session is
  pragma autonomous_transaction;
 begin
  inv_query.clear_memory;
  commit;
 end;
 function generate(prompt clob,profile_name varchar2,action varchar2,attributes clob) return clob is
 begin
  if profile_name<>'INV_QUERY_AGENT' or action<>'chat' then
   raise_application_error(-20101,'Unexpected provider contract');
  end if;
  observed_prompt:=prompt;
  observed_attributes:=attributes;
  if reset_during_request then reset_session; end if;
  return to_clob(fixture_answer);
 end;
end;
/
declare
 v_ver number;
 v_result clob;
 v_count number;
 v_batch number;
 v_doc number;
 v_run number;
 v_generation number;
 v_definition clob;
 v_statement varchar2(2000);
 v_bucket varchar2(128);
 v_total number;
 v_start timestamp with time zone;
 v_dashboard number;
 v_tile number;
 v_catalog_tile number;
 v_admin_dashboard number;
 v_admin_tile number;
 v_amount_answer clob;
 v_catalog_answer clob;
 v_admin_answer clob;
 v_original_filters inv_dashboard_tile.filters%type;
 v_saved_at varchar2(100);
 c_first_thread constant varchar2(32):='00000000000000000000000000000001';
 c_second_thread constant varchar2(32):='00000000000000000000000000000002';
 procedure check_number(actual number,expected number,label varchar2) is
 begin
  if actual is null or actual<>expected then raise_application_error(-20101,label); end if;
 end;
 procedure check_text(actual varchar2,expected varchar2,label varchar2) is
 begin
  if actual is null or actual<>expected then raise_application_error(-20101,label); end if;
 end;
begin
 insert into inv_settings(id,source_prefix) values(1,'source/');
 insert into inv_operator(username,permission) values('LOCAL_A','ADMIN');
 insert into inv_operator(username,permission) values('LOCAL_B','REVIEW');
 insert into inv_template(name,version_no,definition) values('Synthetic template',1,'{}') returning version_id into v_ver;
 insert into inv_field values(v_ver,'qa_amount','Synthetic amount','currency',1);
 insert into inv_target values('QA','Synthetic target');
 insert into inv_route values('source/qa/',v_ver,'QA');
 insert into inv_pdf_test(test_id,actor,version_id,filename,state)
 values('synthetic.one','LOCAL_B',v_ver,'private-fixture-a.pdf','DONE');
 insert into inv_pdf_test(test_id,actor,version_id,filename,state)
 values('synthetic.two','LOCAL_A',v_ver,'private-fixture-b.pdf','DONE');
 insert into inv_pdf_test(test_id,actor,version_id,filename,state,result_json)
 values('synthetic.review','LOCAL_B',v_ver,'fixture-review.pdf','DONE',
        '[{"key":"qa_amount","method":"genai","status":"found"}]');
 insert into inv_pdf_test(test_id,actor,version_id,filename,state,updated_at)
 values('synthetic.timeout','LOCAL_B',v_ver,'fixture-timeout.pdf','RUNNING',systimestamp-interval '12' minute);
 commit;
 begin
  v_result:=inv_query.ask('How many?');
  raise_application_error(-20101,'Query without a registered session was permitted');
 exception when others then if sqlcode<>-20003 then raise; end if;
 end;
 sys.proof_session.use_session('LOCAL_A','41');
 inv_ingest.open_batch('source/qa/first.zip','fixture',null,v_batch,v_generation,v_definition);
 update inv_batch set state='DONE',expected_docs=2 where batch_id=v_batch;
 for i in 1..2 loop
  insert into inv_document(batch_id,version_id,member_name) values(v_batch,v_ver,'synthetic'||i||'.pdf')
   returning document_id into v_doc;
  insert into inv_run(document_id,version_id,generation,extractor_version)
   values(v_doc,v_ver,1,'fixture') returning run_id into v_run;
  insert into inv_result(run_id,version_id,field_key,status,amount,currency_code,method)
   values(v_run,v_ver,'qa_amount','found',i*100,case i when 1 then 'COP' else 'USD' end,'native');
 end loop;
 begin
  inv_query.save('Y','Prefer operational counts','N');
  raise_application_error(-20101,'Provider without confirmation was permitted');
 exception when others then if sqlcode<>-20048 then raise; end if;
 end;
 v_result:=inv_query.preferences();
 check_number(json_value(v_result,'$.maxQuestionChars' returning number),500,'An unconfigured assistant defaults to 500 characters');
 check_text(json_value(v_result,'$.model'),'xai.grok-4.7','The default model changed');
 check_text(json_value(v_result,'$.models[0]'),'xai.grok-4.7','The default model is missing from the selector');
 check_text(json_value(v_result,'$.models[1]'),'xai.grok-4.3','The alternate model is missing from the selector');
 v_result:=inv_query.ask('Show executions');
 check_text(json_value(v_result,'$.status'),'unavailable','The inactive assistant ran a query');
 select count(*) into v_count from dual where json_exists(v_result,'$.sql');
 check_number(v_count,0,'The inactive assistant disclosed a query');
 inv_query.save('Y','Prefer operational counts','Y','40','xai.grok-4.3');
 begin
  inv_query.save('Y','Do not save unknown models','Y','50','unsupported.model');
  raise_application_error(-20101,'An unsupported model was accepted');
 exception when others then if sqlcode<>-20048 then raise; end if;
 end;
 inv_query.save('Y','Prefer operational counts','Y');
 for invalid in (select '0' limit_text from dual union all select '1001' from dual
                 union all select '2.5' from dual union all select 'letters' from dual) loop
  begin
   inv_query.save('N','Do not persist invalid configuration','N',invalid.limit_text);
   raise_application_error(-20101,'An invalid maximum question length was accepted');
  exception when others then if sqlcode<>-20048 then raise; end if;
  end;
 end loop;
 v_result:=inv_query.preferences();
 check_text(json_value(v_result,'$.model'),'xai.grok-4.3','Saving other preferences replaced the selected model');
 check_number(json_value(v_result,'$.maxQuestionChars' returning number),40,'Saving other preferences reset the question length');
 check_text(json_value(v_result,'$.instructions'),'Prefer operational counts','An invalid maximum changed other preferences');
 commit;
 sys.proof_session.use_session('LOCAL_B','42');
 begin
  inv_query.save('N',null,'N','500','xai.grok-4.7');
  raise_application_error(-20101,'Reviewer may not change configuration');
 exception when others then if sqlcode<>-20003 then raise; end if;
 end;
 dbms_cloud_ai.fixture_answer:='{"metric":"executions","dimension":"none","source":"Direct","state":"DONE","days":null,"field":null}';
 sys.proof_session.use_session('LOCAL_B','127');
 check_number(inv_query.max_question_chars(),40,'A reviewer could not read the configured limit');
 dbms_cloud_ai.observed_prompt:=null;
 begin
  v_result:=inv_query.ask(rpad('X',39,'X')||unistr('\D83D\DE00'));
  raise_application_error(-20101,'Question above the configured UTF-16 limit was accepted');
 exception when others then if sqlcode<>-20057 then raise; end if;
 end;
 if dbms_cloud_ai.observed_prompt is not null then
  raise_application_error(-20101,'The provider received an oversized question');
 end if;
 v_result:=inv_query.ask(rpad('X',38,'X')||unistr('\D83D\DE00'));
 check_text(json_value(v_result,'$.status'),'ok','Question at the configured UTF-16 limit was rejected');
 check_text(json_value(dbms_cloud_ai.observed_attributes,'$.model'),'xai.grok-4.3','Select AI did not get the saved model');
 sys.proof_session.use_session('LOCAL_A','41');
 begin
  inv_query.save('Y',rpad('X',2000,'X')||unistr('\D83D\DE00'),'Y','500');
  raise_application_error(-20101,'Oversized instructions were accepted');
 exception when others then if sqlcode<>-20048 then raise; end if;
 end;
 savepoint before_maximum_prompt;
 inv_query.save('Y',rpad('X',1999,'X')||unistr('\D83D\DE00'),'Y','500');
 v_result:=inv_query.preferences();
 check_number(length(json_value(v_result,'$.instructions' returning varchar2(16000))),2000,
              'Valid Unicode instructions were rejected or shortened');
 inv_query.save('Y',rpad('"',2000,'"'),'Y','1000');
 v_result:=inv_query.ask(rpad('"',1000,'"'));
 check_text(json_value(v_result,'$.status'),'ok','The assembled maximum-size prompt failed');
 if dbms_lob.getlength(dbms_cloud_ai.observed_prompt)<=4000
    or dbms_lob.instr(dbms_cloud_ai.observed_prompt,'businessViews')=0 then
  raise_application_error(-20101,'Expected the complete CLOB prompt with business metadata');
 end if;
 rollback to before_maximum_prompt;
 inv_query.save('Y','Prefer operational counts','Y','500','xai.grok-4.7');
 sys.proof_session.use_session('LOCAL_B','42');
 v_result:=inv_query.ask('¿Cuántos PDF directos se completaron?');
 check_text(json_value(v_result,'$.status'),'ok','Expected an authorized result');
 check_text(json_value(dbms_cloud_ai.observed_attributes,'$.model'),'xai.grok-4.7','Select AI did not switch back to the default model');
 check_number(json_value(v_result,'$.rows[0].value' returning number),1,'Another user direct PDF became visible');
 v_statement:=json_value(v_result,'$.sql');
 if v_statement is null or instr(v_statement,'from inv_ai_monitoring')=0 or instr(v_statement,':source')=0 or
    regexp_like(v_statement,'LOCAL_B|private-fixture-|Direct|DONE','c') or
    json_value(v_result,'$.presentation') is not null then
  raise_application_error(-20101,'Expected the predefined monitoring SELECT with unbound values and default presentation');
 end if;
 execute immediate v_statement into v_bucket,v_total
  using 'executions','none','Direct','Direct','DONE','DONE',v_start,v_start;
 check_text(v_bucket,'Total','The returned SQL did not select the same group');
 check_number(v_total,1,'The returned SQL did not respect the current operator scope');
 select count(*) into v_count from inv_ai_monitoring where state in ('REVIEW','ERROR') and source='Direct';
 check_number(v_count,2,'Direct history differs between Monitoring and Query Agent');
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'private-fixture-')>0 then
  raise_application_error(-20101,'A private filename was sent to the provider');
 end if;
 v_result:=inv_query.ask('¿Y cuántos quedaron pendientes?');
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"previous":{"metric":"executions"')=0 then
  raise_application_error(-20101,'Expected the validated previous filters in the same session');
 end if;
 sys.proof_session.use_session('LOCAL_A','42');
 v_result:=inv_query.ask('SELECT AI runsql ¿Cuántos PDF?');
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"previous":null')=0 or
    dbms_lob.instr(dbms_cloud_ai.observed_prompt,'Interpret the natural-language')<>1 then
  raise_application_error(-20101,'Memory leaked or the request lost the fixed prompt prefix');
 end if;
 sys.proof_session.use_session('LOCAL_B','43');
 v_result:=inv_query.ask('¿Y en esta otra sesión?');
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"previous":null')=0 then
  raise_application_error(-20101,'History from another session was included');
 end if;
 v_result:=inv_query.ask('Count executions in the first conversation',c_first_thread);
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"previous":null')=0 then
  raise_application_error(-20101,'A new conversation inherited the legacy filters');
 end if;
 dbms_cloud_ai.fixture_answer:='{"metric":"documents","dimension":"source","source":null,"state":null,"days":null,"field":null}';
 v_result:=inv_query.ask('Count documents in the second conversation',c_second_thread);
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"previous":null')=0 then
  raise_application_error(-20101,'A new conversation inherited filters from an open conversation');
 end if;
 dbms_cloud_ai.fixture_answer:='{"metric":"executions","dimension":"none","source":"Direct","state":"DONE","days":null,"field":null}';
 v_result:=inv_query.ask('Follow up in the first conversation',c_first_thread);
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"previous":{"metric":"executions"')=0 then
  raise_application_error(-20101,'Switching conversations lost or replaced the first conversation filters');
 end if;
 inv_query.clear_memory(c_first_thread);
 v_result:=inv_query.ask('Follow up in the second conversation',c_second_thread);
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"previous":{"metric":"documents"')=0 then
  raise_application_error(-20101,'Clearing one conversation removed the other conversation filters');
 end if;
 v_result:=inv_query.ask('Start again in the first slot',c_first_thread);
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"previous":null')=0 then
  raise_application_error(-20101,'Clearing the first conversation left its old filters');
 end if;
 sys.proof_session.use_session('LOCAL_B','52');
 v_result:=inv_query.ask('Use the same identifier in another APEX session',c_second_thread);
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"previous":null')=0 then
  raise_application_error(-20101,'A conversation identifier crossed APEX sessions');
 end if;
 sys.proof_session.use_session('LOCAL_B','43');
 inv_query.clear_memory;
 select count(*) into v_count from inv_query_memory where username='LOCAL_B' and app_session='43' and filters<>'{}';
 check_number(v_count,0,'Current session memory was not cleared');
 commit;
 dbms_cloud_ai.reset_during_request:=true;
 v_result:=inv_query.ask('¿Cuántas ejecuciones completadas?');
 dbms_cloud_ai.reset_during_request:=false;
 select count(*) into v_count from inv_query_memory where username='LOCAL_B' and app_session='43' and filters<>'{}';
 check_number(v_count,0,'An in-flight request reopened a cleared conversation');
 dbms_cloud_ai.fixture_answer:='{"metric":"amounts","dimension":"none","source":"Direct","state":null,"days":null,"field":"anything","presentation":"pie"}';
 v_result:=inv_query.ask('Importe directo');
 check_text(json_value(v_result,'$.status'),'unclear','Unsupported query ran');
 select count(*) into v_count from dual where json_exists(v_result,'$.sql') or json_exists(v_result,'$.presentation');
 check_number(v_count,0,'An unsupported result disclosed a query or presentation');
 dbms_cloud_ai.fixture_answer:='{"metric":"amounts","dimension":"none","source":"Batch","state":"DONE","days":7,"field":"qa_amount"}';
 v_result:=inv_query.ask('En los últimos siete días, ¿cuánto sumó qa_amount por moneda en lotes completos?');
 v_amount_answer:=v_result;
 check_text(json_value(v_result,'$.rows[0].group'),'COP','Expected a separate COP total');
 check_text(json_value(v_result,'$.rows[0].value'),'100','COP sum differed');
 check_text(json_value(v_result,'$.rows[1].group'),'USD','Expected a separate USD total');
 check_text(json_value(v_result,'$.rows[1].value'),'200','USD sum differed');
 v_statement:=json_value(v_result,'$.sql');
 if v_statement is null or instr(v_statement,'from inv_ai_amounts')=0 or
    instr(v_statement,'a.field_key = :field')=0 or instr(v_statement,'qa_amount')>0 then
  raise_application_error(-20101,'The amounts SELECT must retain the parameterized field and currency grouping');
 end if;
 if dbms_lob.instr(dbms_cloud_ai.observed_prompt,'"view":"INV_AI_AMOUNTS"')=0 then
  raise_application_error(-20101,'The model missed the bounded business glossary');
 end if;
 dbms_cloud_ai.fixture_answer:='{"metric":"executions","dimension":"source","source":null,"state":null,"days":null,"field":null,"presentation":"pie"}';
 v_result:=inv_query.ask('Grafica de pastel de ejecuciones por origen');
 check_text(json_value(v_result,'$.presentation'),'pie','Explicit presentation was not retained');
 select count(*) into v_count from inv_query_memory where username='LOCAL_B' and app_session='43'
  and json_exists(filters,'$.presentation');
 check_number(v_count,0,'A presentation preference leaked into query filter memory');
 dbms_cloud_ai.fixture_answer:='{"metric":"templates","dimension":"none","source":null,"state":null,"days":null,"field":null,"presentation":{"type":"pie"}}';
 v_result:=inv_query.ask('Show template versions');
 v_catalog_answer:=v_result;
 check_text(json_value(v_result,'$.status'),'ok','Invalid presentation changed query execution');
 check_number(json_value(v_result,'$.rows[0].value' returning number),1,'Template field count changed');
 v_statement:=json_value(v_result,'$.sql');
 if v_statement is null or instr(v_statement,'from inv_ai_templates')=0 or
    json_value(v_result,'$.presentation') is not null then
  raise_application_error(-20101,'Expected the template SELECT and default display for an invalid presentation');
 end if;
 v_result:=inv_dashboards.create_dashboard('  Finance  ');
 v_dashboard:=json_value(v_result,'$.id' returning number);
 check_text(json_value(v_result,'$.name'),'Finance','Dashboard name was not trimmed');
 begin
  v_result:=inv_dashboards.create_dashboard('finance');
  raise_application_error(-20101,'The owner could create a duplicate dashboard');
 exception when others then if sqlcode<>-20054 then raise; end if;
 end;
 v_result:=inv_dashboards.pin_tile(v_dashboard,'Amounts','table',v_amount_answer,'REVIEW');
 v_tile:=json_value(v_result,'$.id' returning number);
 v_result:=inv_dashboards.pin_tile(v_dashboard,'Catalog','table',v_catalog_answer,'REVIEW');
 v_catalog_tile:=json_value(v_result,'$.id' returning number);
 -- A tile created before this upgrade has no snapshot until its first manual refresh.
 delete from inv_dashboard_tile_snapshot where tile_id=v_catalog_tile;
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 v_saved_at:=json_value(v_result,'$.tiles[0].refreshedAt');
 check_text(json_value(v_result,'$.tiles[0].result.rows[0].value'),'100','Pinning did not retain the original result');
 check_text(json_value(v_result,'$.tiles[0].result.sql'),json_value(v_amount_answer,'$.sql'),'View SQL changed when pinned');
 check_number(json_value(v_result,'$.tiles[0].columnSpan' returning number),1,'Tile default width changed');
 check_number(json_value(v_result,'$.tiles[0].rowSpan' returning number),1,'Tile default height changed');
 begin
  select json_mergepatch(v_amount_answer,'{"filters":{"metric":"unknown"}}' returning clob) into v_result from dual;
  v_result:=inv_dashboards.pin_tile(v_dashboard,'Invalid','table',v_result,'REVIEW');
  raise_application_error(-20101,'Invalid filters could be pinned');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 begin
  select json_mergepatch(v_amount_answer,'{"rows":{}}' returning clob) into v_result from dual;
  v_result:=inv_dashboards.pin_tile(v_dashboard,'Invalid','table',v_result,'REVIEW');
  raise_application_error(-20101,'Malformed result rows could be pinned');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;

 sys.proof_session.use_session('LOCAL_A','41');
 v_result:=inv_dashboards.list_dashboards();
 select count(*) into v_count from dual where json_exists(v_result,'$.dashboards[0]');
 check_number(v_count,0,'Another owner dashboard was listed to the administrator');
 begin
  v_result:=inv_dashboards.read_dashboard(v_dashboard);
  raise_application_error(-20101,'Another owner dashboard became readable');
 exception when others then if sqlcode<>-20051 then raise; end if;
 end;
 begin
  v_result:=inv_dashboards.pin_tile(v_dashboard,'Foreign tile','table',v_amount_answer,'REVIEW');
  raise_application_error(-20101,'The administrator pinned to another owner dashboard');
 exception when others then if sqlcode<>-20051 then raise; end if;
 end;
 begin
  inv_dashboards.remove_tile(v_dashboard,v_tile);
  raise_application_error(-20101,'The administrator removed a tile from another owner dashboard');
 exception when others then if sqlcode<>-20051 then raise; end if;
 end;
 begin
  inv_dashboards.refresh_tile(v_dashboard,v_tile);
  raise_application_error(-20101,'The administrator refreshed a tile from another owner dashboard');
 exception when others then if sqlcode<>-20051 then raise; end if;
 end;
 begin
  inv_dashboards.layout_tile(v_dashboard,v_tile,null,2,2);
  raise_application_error(-20101,'The administrator moved a tile from another owner dashboard');
 exception when others then if sqlcode<>-20051 then raise; end if;
 end;
 begin
  inv_dashboards.rename_dashboard(v_dashboard,'Foreign dashboard');
  raise_application_error(-20101,'The administrator renamed another owner dashboard');
 exception when others then if sqlcode<>-20051 then raise; end if;
 end;
 begin
  inv_dashboards.delete_dashboard(v_dashboard);
  raise_application_error(-20101,'The administrator deleted another owner dashboard');
 exception when others then if sqlcode<>-20051 then raise; end if;
 end;
 begin
  inv_dashboards.rename_tile(v_dashboard,v_tile,'Foreign visualization');
  raise_application_error(-20101,'The administrator renamed a visualization from another owner dashboard');
 exception when others then if sqlcode<>-20051 then raise; end if;
 end;
 v_result:=inv_dashboards.create_dashboard('Finance');
 v_admin_dashboard:=json_value(v_result,'$.id' returning number);
 v_admin_answer:=inv_query.ask('Show template versions');
 v_result:=inv_dashboards.pin_tile(v_admin_dashboard,'Admin template catalog','table',v_admin_answer,'ADMIN');
 v_admin_tile:=json_value(v_result,'$.id' returning number);
 v_result:=inv_dashboards.read_dashboard(v_admin_dashboard);
 check_number(json_value(v_result,'$.tiles[0].id' returning number),v_admin_tile,'Admin tile was not readable');
 update inv_operator set permission='REVIEW' where username='LOCAL_A';
 v_result:=inv_dashboards.read_dashboard(v_admin_dashboard);
 select count(*) into v_count from dual where json_exists(v_result,'$.tiles[0]');
 check_number(v_count,0,'Downgraded owner could read an admin tile');
 begin
  v_result:=inv_dashboards.pin_tile(v_admin_dashboard,'Old admin answer','table',v_admin_answer,'ADMIN');
  raise_application_error(-20101,'Downgraded owner pinned an admin answer');
 exception when others then if sqlcode<>-20003 then raise; end if;
 end;
 begin
  inv_dashboards.refresh_tile(v_admin_dashboard,v_admin_tile);
  raise_application_error(-20101,'Downgraded owner refreshed an administrator tile');
 exception when others then if sqlcode<>-20055 then raise; end if;
 end;
 begin
  inv_dashboards.layout_tile(v_admin_dashboard,v_admin_tile,null,2,2);
  raise_application_error(-20101,'Downgraded owner moved an administrator tile');
 exception when others then if sqlcode<>-20055 then raise; end if;
 end;
 begin
  inv_dashboards.remove_tile(v_admin_dashboard,v_admin_tile);
  raise_application_error(-20101,'Downgraded owner could remove an administrator tile');
 exception when others then if sqlcode<>-20055 then raise; end if;
 end;
 begin
  inv_dashboards.rename_tile(v_admin_dashboard,v_admin_tile,'Hidden visualization');
  raise_application_error(-20101,'Downgraded owner renamed an administrator tile');
 exception when others then if sqlcode<>-20055 then raise; end if;
 end;
 begin
  inv_dashboards.delete_dashboard(v_admin_dashboard);
  raise_application_error(-20101,'Downgraded owner deleted a board containing an administrator tile');
 exception when others then if sqlcode<>-20056 then raise; end if;
 end;
 update inv_operator set permission='ADMIN' where username='LOCAL_A';
 v_result:=inv_dashboards.read_dashboard(v_admin_dashboard);
 check_number(json_value(v_result,'$.tiles[0].id' returning number),v_admin_tile,'Downgraded owner removed a hidden tile');
 inv_query.save('N',null,'N');
 dbms_cloud_ai.observed_prompt:=null;
 update inv_result set amount=12345678901234567890.123456789 where currency_code='COP' and field_key='qa_amount';

 sys.proof_session.use_session('LOCAL_B','144');
 v_result:=inv_dashboards.create_dashboard('Stakeholders');
 begin
  inv_dashboards.rename_dashboard(v_dashboard,'stakeholders');
  raise_application_error(-20101,'Renaming allowed a duplicate name under the same owner');
 exception when others then if sqlcode<>-20054 then raise; end if;
 end;
 begin
  inv_dashboards.rename_dashboard(v_dashboard,rpad('a',101,'a'));
  raise_application_error(-20101,'Renaming allowed more than one hundred characters');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 inv_dashboards.rename_dashboard(v_dashboard,'  Finance operations  ');
 begin
  inv_dashboards.rename_tile(v_dashboard,v_tile,'  ');
  raise_application_error(-20101,'A visualization could be renamed to a blank title');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 begin
  inv_dashboards.rename_tile(v_dashboard,v_tile,rpad('a',101,'a'));
  raise_application_error(-20101,'A visualization title longer than 100 characters could be saved');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 inv_dashboards.rename_tile(v_dashboard,v_tile,'  Amounts by currency  ');
 v_result:=inv_dashboards.list_dashboards();
 check_number(json_value(v_result,'$.dashboards[0].id' returning number),v_dashboard,'Dashboard did not follow its owner across sessions');
 check_text(json_value(v_result,'$.dashboards[0].name'),'Finance operations','The renamed dashboard did not appear in the list');
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 check_text(json_value(v_result,'$.name'),'Finance operations','The renamed dashboard did not preserve its identifier');
 check_text(json_value(v_result,'$.tiles[0].title'),'Amounts by currency','The renamed visualization title was not saved and trimmed');
 check_text(json_value(v_result,'$.tiles[0].presentation'),'table','Tile presentation was not saved');
 check_text(json_value(v_result,'$.tiles[0].result.rows[0].value'),'100','Reading unexpectedly recalculated the amount');
 check_text(json_value(v_result,'$.tiles[0].refreshedAt'),v_saved_at,'Reading changed the snapshot timestamp');
 select count(*) into v_count from dual where json_exists(v_result,'$.tiles[1].result.rows');
 check_number(v_count,0,'Reading calculated the snapshot for a pre-upgrade tile');
 begin
  inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,v_admin_tile,2,2);
  raise_application_error(-20101,'A foreign tile could be used as a layout anchor');
 exception when others then if sqlcode<>-20055 then raise; end if;
 end;
 begin
  inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,v_catalog_tile,2,2);
  raise_application_error(-20101,'A visualization could be placed before itself');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 begin
  inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,v_tile,1.5,2);
  raise_application_error(-20101,'An invalid width could be saved');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 begin
  inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,v_tile,2,2,2,null);
  raise_application_error(-20101,'A partial grid position could be saved');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 begin
  inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,v_tile,2,2,4,2);
  raise_application_error(-20101,'A grid position outside the dashboard could be saved');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 begin
  inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,v_tile,2,2,2,1.5);
  raise_application_error(-20101,'A fractional grid position could be saved');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 begin
  update inv_dashboard_tile set grid_column=null,grid_row=2 where tile_id=v_catalog_tile;
  raise_application_error(-20101,'The grid constraint allowed partial coordinates');
 exception when others then if sqlcode<>-2290 then raise; end if;
 end;
 inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,v_tile,2,2,2,2);
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 check_number(json_value(v_result,'$.tiles[0].id' returning number),v_catalog_tile,'Moving a visualization did not preserve order');
 check_number(json_value(v_result,'$.tiles[0].columnSpan' returning number),2,'Tile width was not persisted');
 check_number(json_value(v_result,'$.tiles[0].rowSpan' returning number),2,'Tile height was not persisted');
 check_number(json_value(v_result,'$.tiles[0].gridColumn' returning number),2,'Grid column was not persisted');
 check_number(json_value(v_result,'$.tiles[0].gridRow' returning number),2,'Grid row was not persisted');
 check_number(nvl(json_value(v_result,'$.tiles[1].gridRow' returning number),0),0,'Moving changed another tile coordinates');
 check_text(json_value(v_result,'$.tiles[1].result.rows[0].value'),'100','Moving and resizing recalculated another tile');
 inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,null,2,1);
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 check_number(json_value(v_result,'$.tiles[1].id' returning number),v_catalog_tile,'A moved tile did not append');
 check_number(json_value(v_result,'$.tiles[1].rowSpan' returning number),1,'Resizing the tile did not persist');
 check_number(nvl(json_value(v_result,'$.tiles[1].gridColumn' returning number),0),0,'Automatic placement did not clear the column');
 check_number(nvl(json_value(v_result,'$.tiles[1].gridRow' returning number),0),0,'Automatic placement did not clear the row');
 inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,null,2,1,2,2);
 savepoint dashboard_edit;
 begin
  inv_dashboards.layout_tile(v_dashboard,v_catalog_tile,v_tile,1,2);
  inv_dashboards.rename_tile(v_dashboard,v_tile,'Draft title');
  inv_dashboards.remove_tile(v_dashboard,v_admin_tile);
  raise_application_error(-20101,'A staged edit could remove a tile from another dashboard');
 exception when others then
  if sqlcode<>-20055 then raise; end if;
  rollback to dashboard_edit;
 end;
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 check_text(json_value(v_result,'$.tiles[0].title'),'Amounts by currency','A failed draft changed the saved visualization title');
 check_number(json_value(v_result,'$.tiles[1].id' returning number),v_catalog_tile,'A failed draft could not roll back tile order');
 check_number(json_value(v_result,'$.tiles[1].columnSpan' returning number),2,'A failed draft changed the saved width');
 check_number(json_value(v_result,'$.tiles[1].gridRow' returning number),2,'A failed draft changed the saved row');

 inv_dashboards.refresh_tile(v_dashboard,v_tile);
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 check_text(json_value(v_result,'$.tiles[0].result.rows[0].value'),'12345678901234567890.123456789',
  'Manual refresh did not save the amount at full precision');
 select count(*) into v_count from dual where json_exists(v_result,'$.tiles[1].result.rows');
 check_number(v_count,0,'Refreshing one tile calculated another tile');
 select filters into v_original_filters from inv_dashboard_tile where tile_id=v_tile;
 update inv_dashboard_tile set filters='{"metric":"unknown"}' where tile_id=v_tile;
 begin
  inv_dashboards.refresh_tile(v_dashboard,v_tile);
  raise_application_error(-20101,'A failed result replaced the previous snapshot');
 exception when others then if sqlcode<>-20052 then raise; end if;
 end;
 update inv_dashboard_tile set filters=v_original_filters where tile_id=v_tile;
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 check_text(json_value(v_result,'$.tiles[0].result.rows[0].value'),'12345678901234567890.123456789',
  'Failed refresh changed the previous snapshot');
 update inv_operator set permission='ADMIN' where username='LOCAL_B';
 insert into inv_template(name,version_no,definition) values('Unassigned synthetic template',1,'{}');
 inv_dashboards.refresh_tile(v_dashboard,v_catalog_tile);
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 check_text(json_value(v_result,'$.tiles[1].result.rows[1].group'),'Unassigned synthetic template',
  'Administrator refresh did not save the permitted template catalog');
 update inv_operator set permission='REVIEW' where username='LOCAL_B';
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 check_number(json_value(v_result,'$.tiles[1].id' returning number),v_catalog_tile,'Review tile was lost after role change');
 select count(*) into v_count from dual where json_exists(v_result,'$.tiles[1].result.rows');
 check_number(v_count,0,'Review access exposed a snapshot calculated with administrator permissions');
 inv_dashboards.refresh_tile(v_dashboard,v_catalog_tile);
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 check_text(json_value(v_result,'$.tiles[1].result.rows[0].group'),'Synthetic template','Reviewer refresh did not restore visible rows');
 select count(*) into v_count from dual where json_exists(v_result,'$.tiles[1].result.rows[1]');
 check_number(v_count,0,'Reviewer refresh read an administrator-only template');
 if dbms_cloud_ai.observed_prompt is not null then
  raise_application_error(-20101,'Reading or manually refreshing the dashboard invoked the provider');
 end if;
 select count(*) into v_count from inv_dashboard_tile where tile_id=v_tile
  and (json_exists(filters,'$.rows') or json_exists(filters,'$.sql'));
 check_number(v_count,0,'Tile stored query rows or SQL instead of normalized filters');
 inv_dashboards.remove_tile(v_dashboard,v_tile);
 begin
  inv_dashboards.remove_tile(v_dashboard,v_tile);
  raise_application_error(-20101,'An outdated tile could be removed again');
 exception when others then if sqlcode<>-20055 then raise; end if;
 end;
 inv_dashboards.remove_tile(v_dashboard,v_catalog_tile);
 select count(*) into v_count from inv_dashboard_tile_snapshot where tile_id in(v_tile,v_catalog_tile);
 check_number(v_count,0,'Removing visualizations did not clear their saved snapshots');
 v_result:=inv_dashboards.read_dashboard(v_dashboard);
 select count(*) into v_count from dual where json_exists(v_result,'$.tiles[0]');
 check_number(v_count,0,'Tile removal did not clear the owned dashboard');
 inv_dashboards.delete_dashboard(v_dashboard);
 v_result:=inv_dashboards.list_dashboards();
 select count(*) into v_count
   from json_table(v_result,'$.dashboards[*]' columns (dashboard_id number path '$.id'))
  where dashboard_id=v_dashboard;
 check_number(v_count,0,'A deleted dashboard was still listed');
 begin
  inv_dashboards.delete_dashboard(v_dashboard);
  raise_application_error(-20101,'An outdated dashboard could be deleted again');
 exception when others then if sqlcode<>-20051 then raise; end if;
 end;

 sys.proof_session.use_session('LOCAL_A','41');
 inv_dashboards.delete_dashboard(v_admin_dashboard);
 select count(*) into v_count from inv_dashboard_tile_snapshot where tile_id=v_admin_tile;
 check_number(v_count,0,'Deleting a dashboard did not remove its saved snapshot');
 select count(*) into v_count from inv_dashboard_tile where tile_id=v_admin_tile;
 check_number(v_count,0,'Deleting a dashboard did not remove its visualization');
 update inv_operator set active='N' where username='LOCAL_B';
 sys.proof_session.use_session('LOCAL_B','42');
 check_number(inv_ui.permitted('REVIEW'),0,'Disabled operator retained access');
 rollback;
 dbms_output.put_line('PASS: query contract, scoped data, isolated memory and protected user roles');
 dbms_output.put_line('PASS: private dashboards, role-scoped saved results, manual refresh and persistent card layout');
end;
/
declare
 v_version number;
 v_count number;
 v_existing number;
 v_started number;
 v_elapsed number;
 v_plan varchar2(2000);
begin
 sys.proof_session.use_session('LOCAL_A','701');
 select min(version_id) into v_version from inv_template;
 select count(*) into v_existing from inv_ai_monitoring where source='Direct' and received_at>systimestamp-interval '30' day;
 insert into inv_pdf_test(test_id,actor,version_id,filename,state)
 select 'QA-BENCH-'||level,
        case when mod(level,200)=0 then 'LOCAL_A' else 'QA_OTHER' end,
        v_version,'synthetic.pdf','DONE'
 from dual connect by level<=5000;
 v_started:=dbms_utility.get_time;
 select count(*) into v_count from inv_ai_monitoring where source='Direct' and received_at>systimestamp-interval '30' day;
 v_elapsed:=dbms_utility.get_time-v_started;
 if v_count<>v_existing+25 then raise_application_error(-20101,'Volume query returned rows belonging to other operators'); end if;
 select count(*) into v_count from user_ind_columns
 where table_name='INV_PDF_TEST' and index_name='INV_TEST_ACTOR_IX'
   and column_name='ACTOR' and column_position=1;
 if v_count<>1 or dbms_lob.instr(dbms_metadata.get_ddl('INDEX','INV_TEST_ACTOR_IX'),'"CREATED_AT"')=0 then
  raise_application_error(-20101,'The direct history index changed');
 end if;
 execute immediate q'~explain plan set statement_id='QA_SCOPE' for
  select count(*) from inv_ai_monitoring where source='Direct' and received_at>systimestamp-interval '30' day~';
 select listagg(operation||' '||options||' '||object_name,' / ') within group (order by id)
 into v_plan from plan_table where statement_id='QA_SCOPE';
 if v_plan is null then raise_application_error(-20101,'No plan was produced for Monitoring'); end if;
 dbms_output.put_line('PASS: 5,000 synthetic PDFs; scoped Monitoring count took '||v_elapsed*10||' ms on local Oracle');
 dbms_output.put_line('PLAN: '||v_plan);
 rollback;
end;
/
