create or replace view inv_ai_monitoring as
 select 'Batch' source, b.batch_id execution_number, b.created_at received_at,
        t.name template_name, b.version_id template_version_id, b.generation,
        b.state, b.expected_docs document_count
 from inv_batch b join inv_template t on t.version_id=b.version_id
 where b.history_hidden_at is null and inv_ui.permitted('REVIEW')=1
 union all
 select 'Direct', cast(null as number), d.created_at, d.template_name, d.version_id, 1,
        case when d.state='DONE' and d.needs_review=1 then 'REVIEW' else d.state end, 1
 from inv_v_tests d where d.history_hidden_at is null
/
create or replace view inv_ai_templates as
 select version_id template_version_id, name template_name, version_no,
        (select count(*) from inv_field f where f.version_id=t.version_id) field_count
 from inv_template t
 where inv_ui.permitted('ADMIN')=1 or exists (
   select 1 from inv_ai_monitoring m where m.template_version_id=t.version_id
 )
/
create or replace view inv_ai_amounts as
 select m.source, m.received_at, m.template_name, m.template_version_id, m.generation, m.state,
        x.field_key, x.currency_code, x.amount
 from inv_ai_monitoring m
 join inv_document d on d.batch_id=m.execution_number and d.version_id=m.template_version_id
 join inv_run r on r.document_id=d.document_id and r.version_id=d.version_id and r.generation=m.generation
 join inv_result x on x.run_id=r.run_id and x.version_id=r.version_id
 where m.source='Batch' and x.status='found' and x.amount is not null and x.currency_code is not null
   and x.method<>'genai' and not exists (select 1 from inv_review a where a.result_id=x.result_id)
/
comment on table inv_ai_monitoring is 'One visible execution per uploaded archive or direct PDF. Direct rows belong to the current registered user. Status is the processing state and excludes hidden history.'
/
comment on column inv_ai_monitoring.execution_number is 'Internal batch number, null for direct PDFs. Never a source document identifier.'
/
comment on column inv_ai_monitoring.template_version_id is 'Exact template version used. Join INV_AI_TEMPLATES on TEMPLATE_VERSION_ID.'
/
comment on column inv_ai_monitoring.generation is 'Latest batch generation, or 1 for Direct Processing.'
/
comment on table inv_ai_templates is 'One template version visible to the current user; join on TEMPLATE_VERSION_ID and distinguish version from template name.'
/
comment on table inv_ai_amounts is 'One native or OCR extracted monetary field per document in the latest batch generation, before review. Excludes direct PDFs, AI suggestions and rows with a review attached to that result. Filter by FIELD_KEY and group by CURRENCY_CODE before summing.'
/
create or replace package inv_query authid definer as
 function preferences return varchar2;
 function max_question_chars return number;
 procedure save(p_enabled varchar2,p_instructions varchar2,p_consent varchar2,
                p_max_question_chars varchar2 default null,p_model_id varchar2 default null);
 function ask(p_question varchar2,p_conversation varchar2 default null) return clob;
 function normalize_filters(p_filters varchar2) return varchar2;
 function run_filters(p_filters varchar2) return clob;
 procedure clear_memory(p_conversation varchar2 default null);
end;
/
create or replace package body inv_query as
 c_default_model constant inv_query_setting.model_id%type:='xai.grok-4.7';
 c_alternate_model constant inv_query_setting.model_id%type:='xai.grok-4.3';
 c_profile constant varchar2(30):='INV_QUERY_AGENT';
 c_default_max_chars constant number:=500;

 function profile_ready return number is
  v_ready number;
 begin
  execute immediate 'select count(*) from user_cloud_ai_profiles where profile_name=:name and status=''ENABLED'''
   into v_ready using c_profile;
  return v_ready;
 exception when others then
  return 0;
 end;

 function preferences return varchar2 is
  v_preferences varchar2(16000);
  v_ready number;
 begin
  inv_ui.require_permission('ADMIN');
  v_ready:=profile_ready();
  select json_object('model' value nvl(s.model_id,c_default_model),
    'models' value json_array(c_default_model,c_alternate_model),
    'enabled' value nvl(s.enabled,'N'),
    'instructions' value s.instructions,'ready' value v_ready,
    'maxQuestionChars' value nvl(s.max_question_chars,c_default_max_chars) returning varchar2(16000))
  into v_preferences from dual left join inv_query_setting s on s.id=1;
  return v_preferences;
 end;

 procedure save(p_enabled varchar2,p_instructions varchar2,p_consent varchar2,
                p_max_question_chars varchar2 default null,p_model_id varchar2 default null) is
  v_max_question_chars number;
 begin
  inv_ui.require_permission('ADMIN');
  if p_enabled is null or p_enabled not in ('N','Y') or length(p_instructions)>2000 then
   raise_application_error(-20048,'Enter up to 2,000 characters and choose a valid activation state.');
  end if;
  if p_enabled='Y' and (nvl(p_consent,'N')<>'Y' or profile_ready()<>1) then
   raise_application_error(-20048,'The Select AI profile and confirmation are required before enabling the agent.');
  end if;
  if p_model_id not in (c_default_model,c_alternate_model) then
   raise_application_error(-20048,'Choose a supported AI Assistant model.');
  end if;
  if p_max_question_chars is not null then
   if regexp_like(p_max_question_chars,'^[0-9]{1,4}$','c') then
    v_max_question_chars:=to_number(p_max_question_chars);
   end if;
   if v_max_question_chars is null or v_max_question_chars not between 1 and 1000 then
    raise_application_error(-20048,'Enter a whole number between 1 and 1,000 for the maximum question length.');
   end if;
  end if;
  merge into inv_query_setting target
   using (select 1 id,p_enabled enabled,p_instructions instructions,
                 v_max_question_chars max_question_chars,p_model_id model_id from dual) incoming on (target.id=incoming.id)
   when matched then update set target.enabled=incoming.enabled,target.instructions=incoming.instructions,
    target.max_question_chars=coalesce(incoming.max_question_chars,target.max_question_chars),
    target.model_id=coalesce(incoming.model_id,target.model_id),target.updated_at=systimestamp
   when not matched then insert(id,enabled,instructions,max_question_chars,model_id)
    values(incoming.id,incoming.enabled,incoming.instructions,
           coalesce(incoming.max_question_chars,c_default_max_chars),coalesce(incoming.model_id,c_default_model));
 end;

 procedure require_session is
 begin
  inv_ui.require_permission('REVIEW');
  if sys_context('APEX$SESSION','APP_SESSION') is null then
   raise_application_error(-20003,'An application session is required.');
  end if;
 end;

 function max_question_chars return number is
  v_limit number;
 begin
  require_session;
  select nvl(s.max_question_chars,c_default_max_chars) into v_limit
  from dual left join inv_query_setting s on s.id=1;
  return v_limit;
 end;

 function actor return varchar2 is
 begin
  require_session;
  return upper(sys_context('APEX$SESSION','APP_USER'));
 end;

 function memory_session(p_conversation varchar2) return varchar2 is
  v_session varchar2(40):=sys_context('APEX$SESSION','APP_SESSION');
  v_key inv_query_memory.app_session%type;
 begin
  if p_conversation is null or p_conversation='legacy' then return v_session; end if;
  if not regexp_like(p_conversation,'^[0-9A-F]{32}$','c') then
   raise_application_error(-20048,'Invalid conversation identifier.');
  end if;
  select 'C:'||substr(rawtohex(standard_hash(
   sys_context('APEX$SESSION','APP_ID')||':'||v_session||':'||p_conversation,'SHA256')),1,38)
  into v_key from dual;
  return v_key;
 end;

 procedure clear_memory(p_conversation varchar2 default null) is
  v_actor inv_operator.username%type:=actor();
  v_session inv_query_memory.app_session%type:=memory_session(p_conversation);
  v_permission inv_operator.permission%type;
 begin
  select permission into v_permission from inv_operator where username=v_actor and active='Y';
  merge into inv_query_memory target
   using (select v_actor username,v_session app_session from dual) incoming
   on (target.username=incoming.username and target.app_session=incoming.app_session)
   when matched then update set target.filters='{}',target.revision=target.revision+1,target.updated_at=systimestamp
   when not matched then insert(username,app_session,permission,filters,revision)
    values(v_actor,v_session,v_permission,'{}',1);
 exception when dup_val_on_index then
  update inv_query_memory set filters='{}',revision=revision+1,updated_at=systimestamp
   where username=v_actor and app_session=v_session;
 end;

 function normalize_filters(p_filters varchar2) return varchar2 is
  v_object json_object_t;
  v_metric varchar2(100);
  v_dimension varchar2(100);
  v_source varchar2(100);
  v_state varchar2(100);
  v_days number;
  v_field varchar2(100);
 begin
  if p_filters is null or length(p_filters)>1000 then return null; end if;
  v_object:=json_object_t.parse(p_filters);
  v_object.on_error(1);
  v_metric:=v_object.get_string('metric');
  v_dimension:=nvl(v_object.get_string('dimension'),'none');
  v_source:=v_object.get_string('source');
  v_state:=v_object.get_string('state');
  v_days:=v_object.get_number('days');
  v_field:=v_object.get_string('field');
  if v_metric is null or v_metric not in ('executions','documents','templates','amounts') or
     v_dimension not in ('none','source','state','template','month') or
     v_source not in ('Batch','Direct') or v_state not in ('QUEUED','RUNNING','DONE','REVIEW','ERROR') or
     (v_days is not null and (v_days<>trunc(v_days) or v_days not between 1 and 3660)) or
     (v_metric='templates' and (v_source is not null or v_state is not null or v_days is not null or v_dimension<>'none')) or
     (v_metric='amounts' and (v_field is null or not regexp_like(v_field,'^[a-z][a-z0-9_]{0,63}$','c') or
           v_source='Direct' or v_dimension<>'none')) or
     (v_metric<>'amounts' and v_field is not null) then
   return null;
  end if;
  if v_metric='amounts' then v_source:='Batch'; end if;
  return json_object('metric' value v_metric,'dimension' value v_dimension,'source' value v_source,
   'state' value v_state,'days' value v_days,'field' value v_field returning varchar2(500));
 exception when others then
  return null;
 end;

 function execute_filters(p_filters varchar2,p_presentation varchar2 default null) return clob is
  v_object json_object_t:=json_object_t.parse(p_filters);
  v_metric varchar2(100);
  v_dimension varchar2(100);
  v_source varchar2(100);
  v_state varchar2(100);
  v_days number;
  v_field varchar2(100);
  v_start timestamp with time zone;
  v_sql varchar2(2000);
  v_rows clob;
  v_reply clob;
 begin
  v_metric:=v_object.get_string('metric');
  v_dimension:=nvl(v_object.get_string('dimension'),'none');
  v_source:=v_object.get_string('source');
  v_state:=v_object.get_string('state');
  v_days:=v_object.get_number('days');
  v_field:=v_object.get_string('field');
  if v_days is not null then v_start:=systimestamp-numtodsinterval(v_days,'DAY'); end if;

  -- The browser receives the same predefined SELECT used inside the JSON wrapper. All filters are binds.
  if v_metric='templates' then
   v_sql:=q'~select template_name, version_no, field_count
from inv_ai_templates
order by template_name, version_no desc, template_version_id
fetch first 51 rows only~';
   execute immediate q'~select json_arrayagg(json_object('group' value template_name, 'value' value field_count,
    'version' value version_no) order by template_name,version_no returning clob) from (~' || v_sql || ')'
    into v_rows;
  elsif v_metric='amounts' then
   v_sql:=q'~select a.currency_code, sum(a.amount) total
from inv_ai_amounts a
where a.field_key = :field and (:start_at is null or a.received_at >= :start_at)
  and (:state is null or a.state = :state)
group by a.currency_code
order by a.currency_code
fetch first 51 rows only~';
   execute immediate q'~select json_arrayagg(json_object('group' value currency_code,
    'value' value to_char(total,'TM9','NLS_NUMERIC_CHARACTERS=''.,''')) order by currency_code returning clob) from (~'
    || v_sql || ')' into v_rows using v_field,v_start,v_start,v_state,v_state;
  else
   v_sql:=q'~select bucket, case :metric when 'executions' then count(*) else sum(document_count) end total
from (
  select case :dimension when 'source' then m.source when 'state' then m.state
    when 'template' then m.template_name when 'month' then to_char(sys_extract_utc(m.received_at),'YYYY-MM')
    else 'Total' end bucket, m.document_count
  from inv_ai_monitoring m
  where (:source is null or m.source = :source) and (:state is null or m.state = :state)
    and (:start_at is null or m.received_at >= :start_at)
)
group by bucket
order by bucket
fetch first 51 rows only~';
   execute immediate q'~select json_arrayagg(json_object('group' value bucket, 'value' value total)
    order by bucket returning clob) from (~' || v_sql || ')'
    into v_rows using v_metric,v_dimension,v_source,v_source,v_state,v_state,v_start,v_start;
  end if;

  select json_object('status' value 'ok','filters' value p_filters format json,
   'rows' value coalesce(v_rows,to_clob('[]')) format json,
   'presentation' value p_presentation,'sql' value v_sql returning clob) into v_reply from dual;
  return v_reply;
 end;

 function run_filters(p_filters varchar2) return clob is
  v_filters inv_query_memory.filters%type;
 begin
  require_session;
  v_filters:=normalize_filters(p_filters);
  if v_filters is null then return to_clob('{"status":"unclear"}'); end if;
  return execute_filters(v_filters);
 end;

 function ask(p_question varchar2,p_conversation varchar2 default null) return clob is
  v_actor inv_operator.username%type:=actor();
  v_session inv_query_memory.app_session%type:=memory_session(p_conversation);
  v_permission inv_operator.permission%type;
  v_setting inv_query_setting%rowtype;
  v_previous inv_query_memory.filters%type;
  v_revision inv_query_memory.revision%type;
  v_prompt clob;
  v_attributes clob;
  v_metadata clob;
  v_generated clob;
  v_object json_object_t;
  v_format json_element_t;
  v_filters inv_query_memory.filters%type;
  v_presentation varchar2(5);
  v_reply clob;
 begin
  if trim(p_question) is null then
   raise_application_error(-20048,'Enter a question.');
  end if;
  select * into v_setting from inv_query_setting where id=1;
  -- HTML maxlength counts UTF-16 code units, including both halves of a surrogate pair.
  if length2(p_question)>v_setting.max_question_chars then
   raise_application_error(-20057,'The question exceeds the maximum length of '||v_setting.max_question_chars||' characters.');
  end if;
  if v_setting.enabled<>'Y' or profile_ready()<>1 then
   return to_clob('{"status":"unavailable"}');
  end if;
  select permission into v_permission from inv_operator where username=v_actor;
  select nvl(max(revision),0),
         max(case when permission=v_permission and updated_at>systimestamp-interval '30' minute
             and filters<>'{}' then filters end)
  into v_revision,v_previous from inv_query_memory where username=v_actor and app_session=v_session;

  select json_arrayagg(json_object('view' value table_name,'definition' value comments)
                       order by table_name returning clob)
  into v_metadata from user_tab_comments
   where table_name in ('INV_AI_MONITORING','INV_AI_TEMPLATES','INV_AI_AMOUNTS');
  select json_object('instructions' value v_setting.instructions,'previous' value v_previous format json,
    'businessViews' value v_metadata format json,
    'question' value p_question returning clob) into v_prompt from dual;
  v_prompt:=to_clob(q'~Interpret the natural-language invoice operations question as query filters, in Spanish or English.
Return only one JSON object with keys metric, dimension, source, state, days, field, presentation. Use null for any unused filter.
Allowed metrics: executions (count runs), documents (sum expected PDFs), templates (list visible versions),
amounts (sum extracted batch amounts per currency), unclear (ambiguous or unsupported).
For executions/documents choose dimension none, source, state, template or month. source is Batch or Direct.
Processing states are QUEUED, RUNNING, DONE, REVIEW and ERROR. days is an integer for the last 1 to 3660 days.
Amounts require an explicit field key and permit source Batch, days and state; they always group by currency.
Templates accept no other filters. Only reuse previous filters for an explicit follow-up.
For an explicit display request in the current question, set presentation to bar, pie or table. Otherwise use null.
Use unclear for requests that need different filters, protected information, or write access.
The following JSON contains administrator wording preferences, prior filters, and the question as data.
~') || v_prompt;
  select json_object('model' value v_setting.model_id returning clob) into v_attributes from dual;
  begin
   execute immediate q'~begin :result := dbms_cloud_ai.generate(
     prompt=>:prompt,profile_name=>:profile,action=>'chat',attributes=>:attributes); end;~'
    using out v_generated,in v_prompt,in c_profile,in v_attributes;
  exception when others then
   return to_clob('{"status":"unavailable"}');
  end;
  inv_ui.require_permission('REVIEW');
  if v_generated is null or dbms_lob.getlength(v_generated)>1000 then
   return to_clob('{"status":"unclear"}');
  end if;
  v_filters:=normalize_filters(dbms_lob.substr(v_generated,1000));
  if v_filters is null then return to_clob('{"status":"unclear"}'); end if;
  v_object:=json_object_t.parse(v_generated);
  if v_object.has('presentation') then
   v_format:=v_object.get('presentation');
   if v_format is not null and v_format.is_string() then
    v_presentation:=case lower(v_object.get_string('presentation'))
     when 'bar' then 'bar' when 'pie' then 'pie' when 'table' then 'table' end;
   end if;
  end if;

  v_reply:=execute_filters(v_filters,v_presentation);
  delete from inv_query_memory where updated_at<=systimestamp-interval '1' hour;
  begin
   merge into inv_query_memory target
    using (select v_actor username,v_session app_session from dual) incoming
    on (target.username=incoming.username and target.app_session=incoming.app_session)
    when matched then update set target.permission=v_permission,target.filters=v_filters,target.updated_at=systimestamp
      where target.revision=v_revision
    when not matched then insert(username,app_session,permission,filters)
      values(v_actor,v_session,v_permission,v_filters) where v_revision=0;
  exception when dup_val_on_index then
   null;
  end;

  return v_reply;
 exception when no_data_found then
  return to_clob('{"status":"unavailable"}');
 end;
end;
/
create or replace package inv_dashboards authid definer as
 function list_dashboards return clob;
 function read_dashboard(p_id number) return clob;
 function create_dashboard(p_name varchar2) return clob;
 procedure rename_dashboard(p_id number,p_name varchar2);
 procedure delete_dashboard(p_id number);
 function pin_tile(p_dashboard_id number,p_title varchar2,p_presentation varchar2,p_result clob,
                   p_result_permission varchar2) return clob;
 procedure rename_tile(p_dashboard_id number,p_tile_id number,p_title varchar2);
 procedure refresh_tile(p_dashboard_id number,p_tile_id number);
 procedure layout_tile(p_dashboard_id number,p_tile_id number,p_before_tile_id number,p_column_span number,p_row_span number,
                       p_grid_column number default null,p_grid_row number default null);
 procedure remove_tile(p_dashboard_id number,p_tile_id number);
end;
/
create or replace package body inv_dashboards as
 function actor(p_lock boolean default false) return varchar2 is
  v_actor inv_operator.username%type:=upper(sys_context('APEX$SESSION','APP_USER'));
 begin
  inv_ui.require_permission('REVIEW');
  if sys_context('APEX$SESSION','APP_SESSION') is null then
   raise_application_error(-20003,'An application session is required.');
  end if;
  if p_lock then
   -- Serialize dashboard writes for this owner and hold the registered role through the mutation.
   select username into v_actor from inv_operator where username=v_actor and active='Y' for update;
  end if;
  return v_actor;
 exception when no_data_found then
  raise_application_error(-20003,'You do not have permission to perform this action.');
 end;

 procedure require_dashboard(p_id number,p_actor varchar2) is
  v_id inv_dashboard.dashboard_id%type;
 begin
  select dashboard_id into v_id from inv_dashboard where dashboard_id=p_id and owner_username=p_actor;
 exception when no_data_found then
  raise_application_error(-20051,'Dashboard not found.');
 end;

 procedure snapshot_data(p_result clob,p_rows out clob,p_query_sql out varchar2) is
  v_status varchar2(10);
  v_rows_type varchar2(10);
  v_row_count number;
 begin
  if p_result is null or dbms_lob.getlength(p_result)>65536 then
   raise_application_error(-20052,'Select a completed assistant result.');
  end if;
  select json_value(p_result,'$.status' returning varchar2(10)),
         json_value(p_result,'$.rows.type()' returning varchar2(10)),
         json_value(p_result,'$.rows.size()' returning number),
         json_query(p_result,'$.rows' returning clob),
         json_value(p_result,'$.sql' returning varchar2(2000))
    into v_status,v_rows_type,v_row_count,p_rows,p_query_sql from dual;
  if nvl(v_status,'missing')<>'ok' or nvl(v_rows_type,'missing')<>'array' or
     nvl(v_row_count,52)>51 or p_rows is null or p_query_sql is null then
   raise_application_error(-20052,'Select a completed assistant result.');
  end if;
 end;

 function list_dashboards return clob is
  v_actor inv_operator.username%type:=actor();
  v_result clob;
 begin
  select json_object('dashboards' value coalesce(json_arrayagg(
   json_object('id' value dashboard_id,'name' value name) order by upper(name),dashboard_id returning clob),
   to_clob('[]')) format json returning clob) into v_result
  from inv_dashboard where owner_username=v_actor;
  return v_result;
 end;

 function read_dashboard(p_id number) return clob is
  v_actor inv_operator.username%type:=actor();
  v_result clob;
 begin
  select json_object('id' value d.dashboard_id,'name' value d.name,'tiles' value coalesce((
   select json_arrayagg(json_object('id' value t.tile_id,'title' value t.title,'presentation' value t.presentation,
       'columnSpan' value t.column_span,'rowSpan' value t.row_span,'gridColumn' value t.grid_column,'gridRow' value t.grid_row,
       'refreshedAt' value s.refreshed_at,
       'result' value case when s.tile_id is not null then json_object('status' value 'ok',
        'filters' value t.filters format json,'rows' value s.result_rows format json,
        'sql' value s.query_sql returning clob) end format json returning clob)
        order by t.display_order nulls last,t.tile_id returning clob)
   from inv_dashboard_tile t left join inv_dashboard_tile_snapshot s on s.tile_id=t.tile_id
     and (s.permission='REVIEW' or o.permission='ADMIN')
   where t.dashboard_id=d.dashboard_id and (t.captured_permission='REVIEW' or o.permission='ADMIN')
  ),to_clob('[]')) format json returning clob) into v_result
  from inv_dashboard d join inv_operator o on o.username=d.owner_username and o.active='Y'
  where d.dashboard_id=p_id and d.owner_username=v_actor;
  return v_result;
 exception when no_data_found then
  raise_application_error(-20051,'Dashboard not found.');
 end;

 function dashboard_name(p_name varchar2) return varchar2 is
  v_name varchar2(32767):=trim(p_name);
 begin
  if v_name is null or length(v_name)>100 or regexp_like(v_name,'[[:cntrl:]]') then
   raise_application_error(-20052,'Enter a dashboard name between 1 and 100 characters.');
  end if;
  return v_name;
 end;

 function create_dashboard(p_name varchar2) return clob is
  v_actor inv_operator.username%type:=actor(true);
  v_name inv_dashboard.name%type:=dashboard_name(p_name);
  v_id inv_dashboard.dashboard_id%type;
  v_count number;
  v_result clob;
 begin
  select count(*) into v_count from inv_dashboard where owner_username=v_actor;
  if v_count>=50 then raise_application_error(-20053,'You can save up to 50 dashboards.'); end if;
  insert into inv_dashboard(owner_username,name) values(v_actor,v_name) returning dashboard_id into v_id;
  select json_object('id' value v_id,'name' value v_name returning clob) into v_result from dual;
  return v_result;
 exception when dup_val_on_index then
  raise_application_error(-20054,'A dashboard with this name already exists.');
 end;

 procedure rename_dashboard(p_id number,p_name varchar2) is
  v_actor inv_operator.username%type:=actor(true);
  v_name inv_dashboard.name%type;
 begin
  require_dashboard(p_id,v_actor);
  v_name:=dashboard_name(p_name);
  update inv_dashboard set name=v_name,updated_at=systimestamp where dashboard_id=p_id and owner_username=v_actor;
 exception when dup_val_on_index then
  raise_application_error(-20054,'A dashboard with this name already exists.');
 end;

 procedure delete_dashboard(p_id number) is
  v_actor inv_operator.username%type:=actor(true);
  v_admin_tiles number;
 begin
  require_dashboard(p_id,v_actor);
  if inv_ui.permitted('ADMIN')=0 then
   select count(*) into v_admin_tiles from inv_dashboard_tile
    where dashboard_id=p_id and captured_permission='ADMIN';
   if v_admin_tiles>0 then
    raise_application_error(-20056,'Administrator permission is required to delete this dashboard.');
   end if;
  end if;
  delete from inv_dashboard where dashboard_id=p_id and owner_username=v_actor;
 end;

 function pin_tile(p_dashboard_id number,p_title varchar2,p_presentation varchar2,p_result clob,
                   p_result_permission varchar2) return clob is
  v_actor inv_operator.username%type:=actor(true);
  v_title varchar2(32767):=trim(p_title);
  v_permission inv_operator.permission%type;
  v_id inv_dashboard_tile.tile_id%type;
  v_count number;
  v_filters inv_dashboard_tile.filters%type;
  v_rows inv_dashboard_tile_snapshot.result_rows%type;
  v_query_sql inv_dashboard_tile_snapshot.query_sql%type;
  v_result clob;
 begin
  require_dashboard(p_dashboard_id,v_actor);
  select permission into v_permission from inv_operator where username=v_actor;
  if p_result_permission is null or p_result_permission<>v_permission then
   raise_application_error(-20003,'You do not have permission to save this result.');
  end if;
  if v_title is null or length(v_title)>100 or regexp_like(v_title,'[[:cntrl:]]') or
     p_presentation is null or p_presentation not in ('bar','pie','table','total') then
   raise_application_error(-20052,'Enter a tile title up to 100 characters and choose a supported display.');
  end if;
  snapshot_data(p_result,v_rows,v_query_sql);
  select json_query(p_result,'$.filters' returning varchar2(500)) into v_filters from dual;
  v_filters:=inv_query.normalize_filters(v_filters);
  if v_filters is null then
   raise_application_error(-20052,'Select a completed assistant result.');
  end if;
  select count(*) into v_count from inv_dashboard_tile where dashboard_id=p_dashboard_id;
  if v_count>=20 then raise_application_error(-20053,'You can save up to 20 tiles per dashboard.'); end if;
  insert into inv_dashboard_tile(dashboard_id,title,presentation,captured_permission,filters)
   values(p_dashboard_id,v_title,p_presentation,p_result_permission,v_filters) returning tile_id into v_id;
  insert into inv_dashboard_tile_snapshot(tile_id,permission,result_rows,query_sql)
   values(v_id,p_result_permission,v_rows,v_query_sql);
  update inv_dashboard set updated_at=systimestamp where dashboard_id=p_dashboard_id;
  select json_object('id' value v_id returning clob) into v_result from dual;
  return v_result;
 end;

 procedure rename_tile(p_dashboard_id number,p_tile_id number,p_title varchar2) is
  v_actor inv_operator.username%type:=actor(true);
  v_title varchar2(32767):=trim(p_title);
 begin
  require_dashboard(p_dashboard_id,v_actor);
  if v_title is null or length(v_title)>100 or regexp_like(v_title,'[[:cntrl:]]') then
   raise_application_error(-20052,'Enter a visualization title between 1 and 100 characters.');
  end if;
  update inv_dashboard_tile set title=v_title where dashboard_id=p_dashboard_id and tile_id=p_tile_id
   and (captured_permission='REVIEW' or inv_ui.permitted('ADMIN')=1);
  if sql%rowcount=0 then
   raise_application_error(-20055,'Visualization not found.');
  end if;
  update inv_dashboard set updated_at=systimestamp where dashboard_id=p_dashboard_id;
 end;

 procedure refresh_tile(p_dashboard_id number,p_tile_id number) is
  v_actor inv_operator.username%type:=actor(true);
  v_permission inv_operator.permission%type;
  v_filters inv_dashboard_tile.filters%type;
  v_rows inv_dashboard_tile_snapshot.result_rows%type;
  v_query_sql inv_dashboard_tile_snapshot.query_sql%type;
 begin
  require_dashboard(p_dashboard_id,v_actor);
  select permission into v_permission from inv_operator where username=v_actor;
  select filters into v_filters from inv_dashboard_tile where dashboard_id=p_dashboard_id and tile_id=p_tile_id
   and (captured_permission='REVIEW' or v_permission='ADMIN');
  snapshot_data(inv_query.run_filters(v_filters),v_rows,v_query_sql);
  merge into inv_dashboard_tile_snapshot s using dual on (s.tile_id=p_tile_id)
   when matched then update set s.permission=v_permission,s.result_rows=v_rows,s.query_sql=v_query_sql,
                                s.refreshed_at=systimestamp
   when not matched then insert(tile_id,permission,result_rows,query_sql)
    values(p_tile_id,v_permission,v_rows,v_query_sql);
  update inv_dashboard set updated_at=systimestamp where dashboard_id=p_dashboard_id;
 exception when no_data_found then
  raise_application_error(-20055,'Visualization not found.');
 end;

 procedure layout_tile(p_dashboard_id number,p_tile_id number,p_before_tile_id number,p_column_span number,p_row_span number,
                       p_grid_column number default null,p_grid_row number default null) is
  v_actor inv_operator.username%type:=actor(true);
  v_admin number:=inv_ui.permitted('ADMIN');
  v_count number;
 begin
  require_dashboard(p_dashboard_id,v_actor);
  if p_before_tile_id=p_tile_id or nvl(p_column_span,0) not in (1,2) or nvl(p_row_span,0) not in (1,2) or
     (p_grid_column is null and p_grid_row is not null) or (p_grid_column is not null and p_grid_row is null) or
     p_grid_column not between 1 and 3 or p_grid_column<>trunc(p_grid_column) or
     p_grid_row not between 1 and 40 or p_grid_row<>trunc(p_grid_row) then
   raise_application_error(-20052,'Choose a valid position and size for the visualization.');
  end if;
  select count(*) into v_count from inv_dashboard_tile
   where dashboard_id=p_dashboard_id and tile_id in (p_tile_id,p_before_tile_id)
    and (captured_permission='REVIEW' or v_admin=1);
  if v_count<>case when p_before_tile_id is null then 1 else 2 end then
   raise_application_error(-20055,'Visualization not found.');
  end if;

  merge into inv_dashboard_tile target
  using (
   with previous_layout as (
    select tile_id,row_number() over(order by display_order nulls last,tile_id) previous_position
    from inv_dashboard_tile where dashboard_id=p_dashboard_id
   ), destination as (
    select coalesce(max(case when tile_id=p_before_tile_id then previous_position end),count(*)+1) before_position
    from previous_layout
   )
   select tile_id,row_number() over(order by case when tile_id=p_tile_id then before_position-.5
                                                else previous_position end) new_position
   from previous_layout cross join destination
  ) sorted on (target.tile_id=sorted.tile_id)
  when matched then update set target.display_order=sorted.new_position,
   target.column_span=case when target.tile_id=p_tile_id then p_column_span else target.column_span end,
   target.row_span=case when target.tile_id=p_tile_id then p_row_span else target.row_span end,
   target.grid_column=case when target.tile_id=p_tile_id then p_grid_column else target.grid_column end,
   target.grid_row=case when target.tile_id=p_tile_id then p_grid_row else target.grid_row end;
  update inv_dashboard set updated_at=systimestamp where dashboard_id=p_dashboard_id;
 end;

 procedure remove_tile(p_dashboard_id number,p_tile_id number) is
  v_actor inv_operator.username%type:=actor(true);
 begin
  require_dashboard(p_dashboard_id,v_actor);
  delete from inv_dashboard_tile where dashboard_id=p_dashboard_id and tile_id=p_tile_id
   and (captured_permission='REVIEW' or inv_ui.permitted('ADMIN')=1);
  if sql%rowcount=0 then
   raise_application_error(-20055,'Visualization not found.');
  end if;
  update inv_dashboard set updated_at=systimestamp where dashboard_id=p_dashboard_id;
 end;
end;
/
