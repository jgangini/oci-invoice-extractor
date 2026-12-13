create or replace package inv_catalog authid definer as
 function default_prefix return varchar2;
 function current_id return number;
 procedure save_template(p_definition clob,p_id out number);
 procedure save_template(p_definition clob,p_id out number,p_previous_id number);
 procedure ensure_prefix(p_version_id number);
end;
/
create or replace package body inv_catalog as
 function default_prefix return varchar2 is v_prefix inv_route.prefix%type;
 begin
  select min(r.prefix) keep(dense_rank first order by
         case when r.prefix=s.source_prefix||'billing/' then 0 else 1 end)
   into v_prefix from inv_route r cross join inv_settings s
   where s.id=1 and r.prefix<>s.source_prefix and substr(r.prefix,1,length(s.source_prefix))=s.source_prefix;
  return v_prefix;
 end;
 procedure ensure_prefix(p_version_id number) is
  v_base inv_settings.object_base_url%type; v_prefix inv_route.prefix%type; v_url varchar2(4000);
 begin
  select s.object_base_url,r.prefix into v_base,v_prefix from inv_settings s cross join inv_route r
   where s.id=1 and r.version_id=p_version_id and r.prefix<>s.source_prefix
     and substr(r.prefix,1,length(s.source_prefix))=s.source_prefix;
  if v_base is null then raise_application_error(-20022,'The source bucket has not been configured.'); end if;
  v_url:=v_base||replace(utl_url.escape(v_prefix,true,'AL32UTF8'),'%2F','/');
  execute immediate q'~declare r dbms_cloud_types.resp; code number; uri varchar2(4000):=:url; begin
    begin
      r:=dbms_cloud.send_request(credential_name=>'OCI$RESOURCE_PRINCIPAL',uri=>uri,method=>'PUT',
        headers=>'{"Content-Type":"application/x-directory","If-None-Match":"*"}',body=>empty_blob());
      code:=dbms_cloud.get_response_status_code(r);
    exception when others then
      if sqlcode=-20412 then code:=412;
      elsif sqlcode=-20404 then code:=404;
      else raise;
      end if;
    end;
    if code=404 then
      r:=dbms_cloud.send_request(credential_name=>'OCI$RESOURCE_PRINCIPAL',uri=>uri,method=>'HEAD');
      code:=dbms_cloud.get_response_status_code(r);
    end if;
    if code not in (200,201,412) then raise_application_error(-20022,'Could not create the template folder.'); end if;
   end;~' using v_url;
 end;
 function current_id return number is
  v_id number; v_prefix inv_route.prefix%type:=default_prefix();
 begin
  select max(version_id) into v_id from inv_route where prefix=v_prefix;
  return v_id;
 end;
 procedure save_template(p_definition clob,p_id out number) is
 begin
  save_template(p_definition,p_id,current_id());
 end;
 procedure save_template(p_definition clob,p_id out number,p_previous_id number) is
  obj json_object_t; fields json_array_t; field json_object_t; labels json_array_t;
  nm varchar2(100); ver number; k varchar2(64); typ varchar2(12); fmt varchar2(12);
  v_label varchar2(200); v_required number; v_valid number; v_payload clob; v_existing clob;
  v_root inv_settings.source_prefix%type; v_slug varchar2(100); v_count number;
 begin
  savepoint save_catalog;
  if p_definition is null or dbms_lob.getlength(p_definition)>250000 then
   raise_application_error(-20011,'Enter a valid JSON template within the size limit.'); end if;
  select case when p_definition is json strict with unique keys then 1 else 0 end into v_valid from dual;
  if v_valid=0 then raise_application_error(-20011,'The template must contain valid JSON with unique properties.'); end if;
  obj:=json_object_t.parse(p_definition); nm:=trim(obj.get_string('name'));
  fields:=obj.get_array('fields');
  if nm is null or fields is null or fields.get_size not between 1 and 100 then
   raise_application_error(-20011,'Check the template name and fields.'); end if;
  obj.remove('version');
  obj.put('name',nm);
  v_payload:=obj.to_clob();
  select source_prefix into v_root from inv_settings where id=1 for update;
  select count(*) into v_count from inv_route r join inv_template t on t.version_id=r.version_id
   where lower(t.name)=lower(nm) and (p_previous_id is null or r.version_id<>p_previous_id);
  if v_count>0 then raise_application_error(-20011,'A template with this name already exists.'); end if;
  if p_previous_id is null then
   v_slug:=trim(both '-' from regexp_replace(lower(nm),'[^a-z0-9]+','-',1,0,'c'));
   if v_slug is null or lengthb(v_root)+lengthb(v_slug)+1>512 then
    raise_application_error(-20004,'Choose a name containing letters A–Z or digits that fits in the source path.');
   end if;
   select count(*) into v_count from inv_route where prefix<>v_root and
    (substr(prefix,1,length(v_root||v_slug||'/'))=v_root||v_slug||'/'
     or substr(v_root||v_slug||'/',1,length(prefix))=prefix);
   if v_count>0 then raise_application_error(-20005,'This source folder already has a template.'); end if;
  else
   select count(*) into v_count from inv_route where version_id=p_previous_id;
   if v_count=0 then raise_application_error(-20011,'The template has changed. Reload it before saving.'); end if;
   select definition into v_existing from inv_template where version_id=p_previous_id;
   if dbms_lob.compare(v_existing,v_payload)=0 then p_id:=p_previous_id; return; end if;
  end if;
  select nvl(max(version_no),0)+1 into ver from inv_template;
  insert into inv_template(name,version_no,definition) values(nm,ver,v_payload) returning version_id into p_id;
  for i in 0..fields.get_size-1 loop
   field:=treat(fields.get(i) as json_object_t); k:=field.get_string('key'); typ:=field.get_string('type');
   fmt:=coalesce(field.get_string('format'),typ); labels:=field.get_array('labels');
   if k is null or not regexp_like(k,'^[a-z][a-z0-9_]{0,63}$','c') or typ is null or typ not in ('string','date','currency')
    or not (fmt=typ or (typ='string' and fmt='year')) or labels is null or labels.get_size not between 1 and 25
    or field.get_string('applicability') is null or field.get_string('applicability') not in ('required','optional','conditional') then
    raise_application_error(-20011,'The field definition is invalid.'); end if;
   if field.has('currency') and (typ<>'currency' or not field.get('currency').is_string
      or field.get_string('currency') is null or not regexp_like(field.get_string('currency'),'^[A-Z]{3}$','c')) then
    raise_application_error(-20011,'Use a three-letter currency code for currency fields.'); end if;
   if field.has('definition') and (not field.get('definition').is_string
      or length(field.get_string('definition'))>1000) then
    raise_application_error(-20011,'Each field description must be text up to 1,000 characters.'); end if;
   for j in 0..labels.get_size-1 loop
    if not labels.get(j).is_string or trim(labels.get_string(j)) is null or length(labels.get_string(j))>100 then
     raise_application_error(-20011,'Each extraction label must contain 1 to 100 characters.'); end if;
   end loop;
   v_label:=field.get_string('label');
   v_required:=case when field.get_string('applicability')='required' then 1 else 0 end;
   insert into inv_field values(p_id,k,v_label,typ,v_required);
  end loop;
  if p_previous_id is null then
   insert into inv_route(prefix,version_id,target_key) values(v_root||v_slug||'/',p_id,'FACTURAS');
  else
   update inv_route set version_id=p_id where version_id=p_previous_id;
  end if;
 exception when others then
  rollback to save_catalog;
  raise;
 end;
end;
/


create or replace package inv_ingest authid definer as
 procedure open_batch(p_key varchar2,p_etag varchar2,p_version varchar2,p_id out number,p_generation out number,p_definition out clob);
 procedure resume_batch(p_id number,p_generation number,p_key out varchar2,p_etag out varchar2,p_version out varchar2);
 procedure index_members(p_batch number,p_generation number,p_names clob,p_completed out clob);
 procedure start_member(p_batch number,p_generation number,p_name varchar2,p_engine varchar2,p_run out number);
 procedure save_fields(p_run number,p_values clob);
 procedure fail_member(p_run number,p_code varchar2);
 procedure finish_batch(p_batch number,p_generation number,p_expected number,p_error varchar2 default null);
end;
/
create or replace package body inv_ingest as
 procedure open_batch(p_key varchar2,p_etag varchar2,p_version varchar2,p_id out number,p_generation out number,p_definition out clob) is
  v_prefix inv_route.prefix%type; v_version inv_route.version_id%type; v_target inv_route.target_key%type;
 begin
  begin
   select batch_id into p_id from inv_batch where object_key=p_key and ((p_version is not null and source_version=p_version) or (p_version is null and source_version is null and etag=p_etag));
  exception when no_data_found then
   begin
    select r.prefix,r.version_id,r.target_key into v_prefix,v_version,v_target from inv_route r
     where r.prefix=(select max(m.prefix) keep (dense_rank last order by length(m.prefix))
       from inv_route m cross join inv_settings s
       where s.id=1 and m.prefix<>s.source_prefix and substr(m.prefix,1,length(s.source_prefix))=s.source_prefix
        and substr(p_key,1,length(m.prefix))=m.prefix)
     for update of r.version_id;
    insert into inv_batch(object_key,etag,source_version,route_prefix,version_id,target_key)
     values(p_key,p_etag,p_version,v_prefix,v_version,v_target);
   exception
    when no_data_found then p_id:=null; return;
    when dup_val_on_index then null;
   end;
   select batch_id into p_id from inv_batch where object_key=p_key and ((p_version is not null and source_version=p_version) or (p_version is null and source_version is null and etag=p_etag));
  end;
  if p_id is not null then
   declare v_state varchar2(12); begin
    select state into v_state from inv_batch where batch_id=p_id;
    if v_state<>'RUNNING' then p_id:=null; return; end if;
   end;
  end if;
  select b.generation,t.definition into p_generation,p_definition from inv_batch b
  join inv_template t on t.version_id=b.version_id where b.batch_id=p_id;
 end;
 procedure resume_batch(p_id number,p_generation number,p_key out varchar2,p_etag out varchar2,p_version out varchar2) is
 begin
  select object_key,etag,source_version into p_key,p_etag,p_version from inv_batch
  where batch_id=p_id and generation=p_generation and state='RUNNING';
 end;
 procedure mark_started(p_doc number,p_generation number) is
  pragma autonomous_transaction;
 begin
  merge into inv_doc_checkpoint c using (select document_id from inv_document where document_id=p_doc) s
   on(c.document_id=s.document_id and c.generation=p_generation)
   when not matched then insert(document_id,generation) values(s.document_id,p_generation);
  commit;
 end;
 procedure mark_finished(p_run number) is
 begin
  update inv_doc_checkpoint set finished_at=systimestamp where (document_id,generation) =
   (select document_id,generation from inv_run where run_id=p_run);
 end;
 procedure start_member(p_batch number,p_generation number,p_name varchar2,p_engine varchar2,p_run out number) is
  v_doc number; v_version number; v_existing number;
 begin
  p_run:=null;
  begin
   select version_id into v_version from inv_batch where batch_id=p_batch and generation=p_generation and state='RUNNING';
  exception when no_data_found then return;
  end;
  begin
   select document_id into v_doc from inv_document where batch_id=p_batch and member_name=p_name;
  exception when no_data_found then
   begin
    insert into inv_document(batch_id,version_id,member_name) values(p_batch,v_version,p_name) returning document_id into v_doc;
   exception when dup_val_on_index then
    select document_id into v_doc from inv_document where batch_id=p_batch and member_name=p_name;
   end;
  end;
  begin
   insert into inv_run(document_id,version_id,generation,extractor_version) values(v_doc,v_version,p_generation,p_engine) returning run_id into p_run;
   mark_started(v_doc,p_generation);
  exception when dup_val_on_index then p_run:=null;
  end;
 end;
 procedure index_members(p_batch number,p_generation number,p_names clob,p_completed out clob) is
  v_version number;
 begin
  begin
   select version_id into v_version from inv_batch where batch_id=p_batch and generation=p_generation and state='RUNNING' for update;
  exception when no_data_found then p_completed:=p_names; return;
  end;
  merge into inv_document d using
   (select member_name from json_table(p_names,'$[*]' error on error columns(member_name varchar2(1024 byte) path '$' error on error))) s
   on(d.batch_id=p_batch and d.member_name=s.member_name)
   when not matched then insert(batch_id,version_id,member_name) values(p_batch,v_version,s.member_name);
  update inv_batch set expected_docs=(select count(*) from inv_document where batch_id=p_batch) where batch_id=p_batch;
  select json_arrayagg(d.member_name returning clob) into p_completed from inv_document d join inv_run r on r.document_id=d.document_id
   where d.batch_id=p_batch and r.generation=p_generation;
 end;
 procedure save_fields(p_run number,p_values clob) is
  v_version number; v_expected number;
 begin
  select version_id into v_version from inv_run where run_id=p_run;
  select count(*) into v_expected from inv_field where version_id=v_version;
  insert into inv_result(run_id,version_id,field_key,status,original_text,normalized_text,amount,currency_code,page_no,method,evidence)
  select p_run,v_version,j.k,j.s,j.raw_value,j.val,
    case when f.data_type='currency' and j.s='found' then to_number(j.val,'999999999999999999999999999999D99','NLS_NUMERIC_CHARACTERS=''.,''') end,
    j.ccy,j.pg,j.m,j.ev from json_table(p_values,'$[*]' error on error columns
     (k varchar2(64) path '$.key',s varchar2(12) path '$.status',raw_value varchar2(2000 char) path '$.original' null on empty,
      val varchar2(2000 char) path '$.normalized' null on empty,ccy varchar2(3) path '$.currency' null on empty,
      pg number path '$.page' null on empty,m varchar2(8) path '$.method' null on empty,ev varchar2(250 char) path '$.evidence' null on empty)) j
   join inv_field f on f.field_key=j.k and f.version_id=v_version;
  if sql%rowcount<>v_expected then raise_application_error(-20001,'The extraction result is incomplete.'); end if;
  mark_finished(p_run);
 end;
 procedure fail_member(p_run number,p_code varchar2) is
 begin
  update inv_run set error_code=p_code where run_id=p_run;
  mark_finished(p_run);
 end;
 procedure finish_batch(p_batch number,p_generation number,p_expected number,p_error varchar2 default null) is
  v_count number; v_errors number; v_review number;
 begin
  select count(*),count(r.error_code) into v_count,v_errors from inv_run r join inv_document d on d.document_id=r.document_id
   where d.batch_id=p_batch and r.generation=p_generation;
  select count(*) into v_review from inv_result x join inv_run r on r.run_id=x.run_id join inv_document d on d.document_id=r.document_id
   join inv_field f on f.version_id=x.version_id and f.field_key=x.field_key where d.batch_id=p_batch and r.generation=p_generation
   and (x.method='genai' or x.status in ('ambiguous','invalid') or (f.required_flag=1 and x.status='absent'));
  update inv_batch set expected_docs=p_expected,error_code=p_error,
   state=case when p_error is not null or p_expected=0 then 'ERROR' when v_count<>p_expected then 'RUNNING'
              when v_errors+v_review>0 then 'REVIEW' else 'DONE' end
   where batch_id=p_batch and generation=p_generation and state='RUNNING';
 end;
end;
/
create or replace package inv_ui authid definer as
 function permitted(p_level varchar2) return number;
 procedure require_permission(p_level varchar2);
 procedure save_template(p_definition clob,p_id out number);
 procedure save_template(p_definition clob,p_id out number,p_previous_id number);
 procedure approve(p_result number,p_last_review number,p_value varchar2,p_reason varchar2);
 procedure review_direct(p_test varchar2,p_field varchar2,p_decision varchar2,p_value varchar2,p_reason varchar2);
 procedure delete_template(p_id number);
 procedure retry_batch(p_batch number);
 procedure hide_execution(p_source varchar2,p_id varchar2);
end;
/
create or replace package body inv_ui as
 function permitted(p_level varchar2) return number is v number;
 begin
  select count(*) into v from inv_operator where username=upper(sys_context('APEX$SESSION','APP_USER')) and active='Y'
   and sys_context('APEX$SESSION','APP_ID')='100'
   and (permission='ADMIN' or permission=p_level); return v;
 end;
 procedure require_permission(p_level varchar2) is
 begin
  if permitted(p_level)=0 then raise_application_error(-20003,'You do not have permission to perform this action.'); end if;
 end;
 procedure hide_execution(p_source varchar2,p_id varchar2) is
  v_actor inv_pdf_test.actor%type:=upper(sys_context('APEX$SESSION','APP_USER'));
  v_batch_id inv_batch.batch_id%type;
 begin
  require_permission('ADMIN');
  if p_source='Batch' and regexp_like(p_id,'^[0-9]{1,38}$','c') then
   v_batch_id:=to_number(p_id);
   update inv_batch set history_hidden_at=coalesce(history_hidden_at,systimestamp),
    history_hidden_by=coalesce(history_hidden_by,v_actor) where batch_id=v_batch_id;
  elsif p_source='Direct' and regexp_like(p_id,'^[0-9a-f]{32}$','c') then
   update inv_pdf_test set history_hidden_at=coalesce(history_hidden_at,systimestamp),
    history_hidden_by=coalesce(history_hidden_by,v_actor) where test_id=p_id and actor=v_actor;
  else
   raise_application_error(-20011,'Choose a valid execution.');
  end if;
  if sql%rowcount=0 then raise_application_error(-20011,'This execution is no longer available.'); end if;
 end;
 procedure save_template(p_definition clob,p_id out number) is
 begin
  save_template(p_definition,p_id,inv_catalog.current_id());
 end;
 procedure save_template(p_definition clob,p_id out number,p_previous_id number) is
 begin
  savepoint save_template_with_prefix;
  require_permission('ADMIN');
  inv_catalog.save_template(p_definition,p_id,p_previous_id);
  if p_previous_id is null then inv_catalog.ensure_prefix(p_id); end if;
 exception when others then
  rollback to save_template_with_prefix;
  raise;
 end;
 procedure delete_template(p_id number) is
  v_root inv_settings.source_prefix%type;
  v_used number;
  referenced_version exception;
  pragma exception_init(referenced_version,-2292);
 begin
  require_permission('ADMIN');
  select source_prefix into v_root from inv_settings where id=1 for update;
  delete from inv_route where version_id=p_id and prefix<>v_root and substr(prefix,1,length(v_root))=v_root;
  if sql%rowcount=0 then raise_application_error(-20011,'The template has changed. Reload the list and try again.'); end if;
  update inv_settings set templates_seeded=1 where id=1 and templates_seeded=0;
  select count(*) into v_used from dual where
   exists(select 1 from inv_batch where version_id=p_id) or
   exists(select 1 from inv_pdf_test where version_id=p_id) or
   exists(select 1 from inv_route where version_id=p_id);
  if v_used=0 then
   savepoint unused_template;
   begin
    delete from inv_field where version_id=p_id;
    delete from inv_template where version_id=p_id;
   exception when referenced_version then rollback to unused_template;
   end;
  end if;
 end;
 procedure approve(p_result number,p_last_review number,p_value varchar2,p_reason varchar2) is
  v_doc number; v_key varchar2(64); v_latest number; v_review number;
 begin
  require_permission('REVIEW');
  if trim(p_value) is null or trim(p_reason) is null then raise_application_error(-20006,'Enter both the corrected value and a reason.'); end if;
  select r.document_id,x.field_key into v_doc,v_key from inv_result x join inv_run r on r.run_id=x.run_id where x.result_id=p_result;
  select document_id into v_doc from inv_document where document_id=v_doc for update;
  select max(x.result_id) keep(dense_rank last order by r.generation), nvl(max(a.review_id),0) into v_latest,v_review
   from inv_result x join inv_run r on r.run_id=x.run_id left join inv_review a on a.result_id=x.result_id
   where r.document_id=v_doc and x.field_key=v_key;
  if p_result<>v_latest or v_review<>nvl(p_last_review,0) then raise_application_error(-20007,'This field has changed. Refresh the page before saving.'); end if;
  insert into inv_review(result_id,approved_value,reason,actor) values(p_result,trim(p_value),trim(p_reason),sys_context('APEX$SESSION','APP_USER'));
 end;
 procedure review_direct(p_test varchar2,p_field varchar2,p_decision varchar2,p_value varchar2,p_reason varchar2) is
  v_id inv_pdf_test.test_id%type;
  v_actor inv_pdf_test.actor%type:=upper(sys_context('APEX$SESSION','APP_USER'));
  v_suggestion inv_direct_review.approved_value%type;
  v_value inv_direct_review.approved_value%type;
 begin
  require_permission('REVIEW');
  if p_decision is null or p_decision not in ('APPROVE','CORRECT') or
     (p_decision='CORRECT' and (p_value is null or p_reason is null or
       not regexp_like(p_value,'[^[:space:]]') or not regexp_like(p_reason,'[^[:space:]]') or
       length(trim(p_value))>2000 or length(trim(p_reason))>500)) then
   raise_application_error(-20006,'Enter both the corrected value and a reason.');
  end if;
  select test_id into v_id from inv_pdf_test
   where test_id=p_test and actor=v_actor and state='DONE' and history_hidden_at is null for update;
  select case when j.status='found' and j.method='genai' then coalesce(j.normalized,j.original) end
   into v_suggestion
   from inv_pdf_test p cross apply json_table(p.result_json,'$[*]' columns (
    field_key varchar2(64) path '$.key', status varchar2(12) path '$.status', method varchar2(8) path '$.method',
    normalized varchar2(2000 char) path '$.normalized', original varchar2(2000 char) path '$.original')) j
   join inv_field f on f.version_id=p.version_id and f.field_key=j.field_key
   where p.test_id=v_id and j.field_key=p_field and (j.method='genai' or j.status in ('ambiguous','invalid'))
     and not exists (select 1 from inv_direct_review a where a.test_id=v_id and a.field_key=p_field);
  if p_decision='APPROVE' then
   if trim(v_suggestion) is null then raise_application_error(-20006,'Correct this field before saving.'); end if;
   v_value:=v_suggestion;
  else
   v_value:=trim(p_value);
  end if;
  insert into inv_direct_review(test_id,field_key,decision,approved_value,reason,actor)
   values(v_id,p_field,p_decision,v_value,case when p_decision='CORRECT' then trim(p_reason) end,v_actor);
 exception
  when no_data_found or dup_val_on_index then
   raise_application_error(-20007,'This field is no longer pending review.');
 end;
 procedure retry_batch(p_batch number) is
  v_url varchar2(2048); v_generation number; v_payload varchar2(500);
 begin
  require_permission('REVIEW');
  update inv_batch set generation=generation+1,state='RUNNING',error_code=null where batch_id=p_batch and state<>'RUNNING' returning generation into v_generation;
  if sql%rowcount=0 then select generation into v_generation from inv_batch where batch_id=p_batch; end if;
  select invoke_url into v_url from inv_settings where id=1;
  if v_url is null then raise_application_error(-20008,'The OCI Functions endpoint is missing.'); end if;
  select json_object('batch_id' value p_batch,'generation' value v_generation) into v_payload from dual;
  commit;
  execute immediate q'~declare r dbms_cloud_types.resp; begin
   r:=dbms_cloud.send_request(credential_name=>'OCI$RESOURCE_PRINCIPAL',uri=>:url,method=>'POST',
    headers=>'{"Content-Type":"application/json","Fn-Invoke-Type":"detached"}',body=>utl_raw.cast_to_raw(:payload));
   if dbms_cloud.get_response_status_code(r) not between 200 and 299 then raise_application_error(-20009,'The batch retry could not be scheduled.'); end if;
  end;~' using v_url,v_payload;
 end;
end;
/

create or replace package inv_vision_settings authid definer as
 function snapshot return varchar2;
 function inventory return clob;
 function models return sys.odcivarchar2list;
 procedure save(p_enabled varchar2,p_model varchar2,p_confirm_external varchar2 default null);
end;
/
create or replace package body inv_vision_settings as
 function deployment_region return varchar2 is
  v_region varchar2(24);
 begin
  select regexp_substr(object_base_url,'^https://objectstorage\.([a-z0-9-]+)\.',1,1,null,1)
   into v_region from inv_settings where id=1;
  return v_region;
 exception when no_data_found then return null;
 end;
 function deployment_compartment return varchar2 is
  v_compartment inv_settings.deployment_compartment_id%type;
 begin
  select deployment_compartment_id into v_compartment from inv_settings where id=1;
  return v_compartment;
 exception when no_data_found then return null;
 end;
 function setting(p_key varchar2) return varchar2 is v_value inv_extraction_setting.setting_value%type;
 begin
  select setting_value into v_value from inv_extraction_setting where setting_key=p_key;
  return v_value;
 exception when no_data_found then return null;
 end;
 function snapshot return varchar2 is
 begin
  return json_object('enabled' value nvl(setting('vision_enabled'),'N'),
     'model' value setting('vision_model'),'compartment' value deployment_compartment(),
     'region' value deployment_region());
 end;
 function inventory return clob is v_inventory clob;
 begin
  if inv_ui.permitted('ADMIN')<>1 then raise_application_error(-20003,'Access denied.'); end if;
  select vision_model_inventory into v_inventory from inv_settings where id=1;
  return v_inventory;
 exception when no_data_found then return null;
 end;
 function models return sys.odcivarchar2list is
  v_url varchar2(4000); v_body clob; v_models sys.odcivarchar2list;
  v_region varchar2(24) := deployment_region();
  v_compartment inv_settings.deployment_compartment_id%type := deployment_compartment();
 begin
  if inv_ui.permitted('ADMIN')<>1 then raise_application_error(-20003,'Access denied.'); end if;
  if v_compartment is null or not regexp_like(v_compartment,'^ocid1\.(compartment|tenancy)\.oc1\.\.[a-z0-9]+$')
     or v_region is null then
   raise_application_error(-20028,'The deployment has no valid OCI model discovery scope.');
  end if;
  v_url:='https://generativeai.'||v_region||'.oci.oraclecloud.com/20231130/modelDiscovery'
   ||'?compartmentId='||v_compartment||'&region='||v_region
   ||'&capability=CHAT&servingMode=ON_DEMAND&modelAccess=HOSTED'
   ||'&isDeprecated=false&isOnDemandRetired=false&limit=100';
  execute immediate q'~declare r dbms_cloud_types.resp; begin
    r:=dbms_cloud.send_request(credential_name=>'OCI$RESOURCE_PRINCIPAL',uri=>:url,method=>'GET');
    if dbms_cloud.get_response_status_code(r)<>200 then
      raise_application_error(-20028,'OCI model discovery is unavailable.');
    end if;
    :payload:=dbms_cloud.get_response_text(r);
   end;~' using in v_url,out v_body;
  select distinct m.model_id bulk collect into v_models
    from json_table(v_body,'$.items[*]' columns(model_id varchar2(255) path '$.modelId',
         model_access varchar2(12) path '$.modelAccess',
         modalities clob format json path '$.modalitySupport',
         availability clob format json path '$.availability')) m
   where m.model_access='HOSTED' and m.model_id not like 'ocid1.%'
     and regexp_like(m.model_id,'^[a-z][a-z0-9_-]*\.[a-zA-Z0-9._-]{1,200}$','c')
     and json_exists(m.modalities,'$[*]?(@.input == "IMAGE" && @.output == "TEXT")')
     and json_exists(m.availability,'$[*]?(@.region == $region && @.servingModes[*] == "ON_DEMAND")'
                     passing v_region as "region")
   order by m.model_id;
  return v_models;
 end;
 procedure check_gemini is
  v_url inv_settings.invoke_url%type; v_response clob; v_status varchar2(30);
 begin
  select invoke_url into v_url from inv_settings where id=1;
  execute immediate q'~declare r dbms_cloud_types.resp; begin
    r:=dbms_cloud.send_request(credential_name=>'OCI$RESOURCE_PRINCIPAL',uri=>:url,method=>'POST',
      headers=>'{"Content-Type":"application/json","Fn-Invoke-Type":"sync"}',
      body=>utl_raw.cast_to_raw('{"operation":"check_gemini_access"}'));
    :payload:=dbms_cloud.get_response_text(r);
   end;~' using in v_url,out v_response;
  v_status:=json_value(v_response,'$.status');
  if v_status='vision_access_denied' then
   raise_application_error(-20030,'The OCI Function needs permission to use Gemini 2.5 Flash in this deployment.');
  end if;
  if nvl(v_status,'unavailable')<>'vision_ready' then
   raise_application_error(-20031,'The OCI Function could not verify access to Gemini 2.5 Flash.');
  end if;
 end;
 procedure save(p_enabled varchar2,p_model varchar2,p_confirm_external varchar2 default null) is
  v_models sys.odcivarchar2list;
  v_match boolean := false;
  v_inventory clob;
  v_available number;
  procedure set_value(p_key varchar2,p_value varchar2) is
  begin
   if p_value is null then delete from inv_extraction_setting where setting_key=p_key; return; end if;
   merge into inv_extraction_setting t using (select p_key k,p_value v from dual) s on (t.setting_key=s.k)
    when matched then update set t.setting_value=s.v
    when not matched then insert(setting_key,setting_value) values(s.k,s.v);
  end;
 begin
  if inv_ui.permitted('ADMIN')<>1 then raise_application_error(-20003,'Access denied.'); end if;
  if p_enabled is null or p_enabled not in ('Y','N') then raise_application_error(-20029,'Select a valid setting.'); end if;
  if p_enabled='Y' and p_model='google.gemini-2.5-flash' then
   if nvl(p_confirm_external,'N')<>'Y' then
    raise_application_error(-20029,'Confirm that invoice page images may be sent to Google.');
   end if;
   v_inventory:=inventory();
   select count(*) into v_available from dual where
    json_exists(v_inventory,'$.models[*]?(@.id == "google.gemini-2.5-flash" && @.access == "PROXY")')
    or json_exists(v_inventory,'$[*]?(@.id == "google.gemini-2.5-flash" && @.access == "PROXY")');
   if v_available<>1 then raise_application_error(-20029,'Gemini 2.5 Flash is unavailable in this deployment.'); end if;
   check_gemini();
  elsif p_enabled='Y' then
   v_models := models();
   for i in 1..v_models.count loop
    if v_models(i)=p_model then v_match:=true; exit; end if;
   end loop;
   if not v_match then raise_application_error(-20029,'Choose a hosted vision model available in this region.'); end if;
  end if;
  set_value('vision_model',p_model);
  set_value('vision_enabled',p_enabled);
 end;
end;
/
create or replace view inv_v_batches as
 with samples as (
 select d.batch_id,r.generation,count(*) processed_docs,count(r.error_code) error_docs,
        max(c.finished_at)-min(c.started_at) elapsed
 from inv_document d join inv_run r on r.document_id=d.document_id
 left join inv_doc_checkpoint c on c.document_id=d.document_id and c.generation=r.generation
 group by d.batch_id,r.generation),
 progress as (
 select s.*,extract(day from elapsed)*86400+extract(hour from elapsed)*3600+
   extract(minute from elapsed)*60+extract(second from elapsed) elapsed_seconds from samples s)
 select b.batch_id,b.object_key,b.target_key,b.generation,b.expected_docs,b.state,b.error_code,b.created_at,
 nvl(p.processed_docs,0) processed_docs,nvl(p.error_docs,0) error_docs,
 greatest(0,b.expected_docs-nvl(p.processed_docs,0)) remaining_docs,
 case when b.state<>'RUNNING' then 0 when p.elapsed_seconds>0 and p.processed_docs>0 then
 ceil(p.elapsed_seconds*greatest(0,b.expected_docs-p.processed_docs)/p.processed_docs) end eta_seconds,
 t.name template_name,b.history_hidden_at
 from inv_batch b join inv_template t on t.version_id=b.version_id
 left join progress p on p.batch_id=b.batch_id and p.generation=b.generation where inv_ui.permitted('REVIEW')=1
/
create or replace view inv_v_results as
 with last_result as (
  select d.batch_id,d.document_id,d.member_name,r.generation,x.*,
   row_number() over(partition by d.document_id,x.field_key order by r.generation desc) seq
  from inv_document d join inv_run r on r.document_id=d.document_id join inv_result x on x.run_id=r.run_id
 ), last_review as (
  select r.document_id,x.field_key,a.*,row_number() over(partition by r.document_id,x.field_key order by a.review_id desc) seq
  from inv_review a join inv_result x on x.result_id=a.result_id join inv_run r on r.run_id=x.run_id
 )
 select x.batch_id,x.document_id,x.member_name,x.generation,x.result_id,x.field_key,f.label,x.original_text,x.normalized_text,
 x.page_no,x.method,x.evidence,x.amount,x.currency_code,x.status,a.review_id,a.reason,a.actor,a.approved_value,
 coalesce(a.approved_value,x.normalized_text) effective_value,
 case when a.review_id is not null and a.result_id<>x.result_id and decode(a.approved_value,x.normalized_text,1,0)=0 then 'DISCREPANCIA'
      when a.review_id is not null then 'APROBADO' when x.method='genai' or x.status in ('ambiguous','invalid') or (x.status='absent' and f.required_flag=1) then 'REVISAR'
      else 'LEIDO' end review_state
 from last_result x join inv_field f on f.version_id=x.version_id and f.field_key=x.field_key
 left join last_review a on a.document_id=x.document_id and a.field_key=x.field_key and a.seq=1
 where x.seq=1 and inv_ui.permitted('REVIEW')=1
/
create or replace view inv_v_active_templates as
 select t.name,t.definition,t.version_id,r.prefix,
  (select count(*) from inv_field f where f.version_id=t.version_id) field_count,
  case when t.version_id=inv_catalog.current_id() then 1 else 0 end is_default
 from inv_template t join inv_route r on r.version_id=t.version_id cross join inv_settings s
 where s.id=1 and r.prefix<>s.source_prefix and substr(r.prefix,1,length(s.source_prefix))=s.source_prefix
/
create or replace view inv_v_templates as
 select name,definition,version_id,prefix,field_count from inv_v_active_templates where inv_ui.permitted('ADMIN')=1
/
create or replace view inv_v_documents as
 select d.batch_id,d.document_id,d.member_name,b.generation,r.error_code,coalesce(c.started_at,r.created_at) created_at,
 case when r.error_code is not null then 'ERROR'
      when exists(select 1 from inv_v_results x where x.document_id=d.document_id and x.generation=b.generation
            and x.review_state in ('REVISAR','DISCREPANCIA')) then 'REVIEW'
      when r.run_id is not null then 'DONE'
      when c.started_at is not null then 'RUNNING' else 'PENDING' end state,c.finished_at,
 t.name template_name,
 (select count(*) from inv_result x where x.run_id=r.run_id and x.status='found') detected_fields,
 (select count(*) from inv_field f where f.version_id=d.version_id) expected_fields
 from inv_document d join inv_batch b on b.batch_id=d.batch_id
 join inv_template t on t.version_id=d.version_id
 left join inv_run r on r.document_id=d.document_id and r.generation=b.generation
 left join inv_doc_checkpoint c on c.document_id=d.document_id and c.generation=b.generation
 where inv_ui.permitted('REVIEW')=1
/
