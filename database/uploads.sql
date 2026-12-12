create or replace package inv_upload authid definer as
 procedure submit_zip(p_prefix varchar2,p_filename varchar2,p_file blob,p_object_key out varchar2);
 procedure test_pdf(p_filename varchar2,p_file blob,p_test_id out varchar2,p_prefix varchar2 default null);
 procedure get_test_pdf(p_test_id varchar2,p_filename out varchar2,p_file out blob);
 procedure get_batch_zip(p_batch_id number,p_filename out varchar2,p_file out blob);
 function test_page_content(p_test_id varchar2,p_page_no number) return blob;
end;
/
create or replace package body inv_upload as
 function object_url(p_base varchar2,p_key varchar2,p_version varchar2 default null) return varchar2 is
  v_url varchar2(4000);
 begin
  v_url:=p_base||replace(utl_url.escape(p_key,true,'AL32UTF8'),'%2F','/');
  if p_version is not null then
   v_url:=v_url||'?versionId='||utl_url.escape(p_version,true,'AL32UTF8');
  end if;
  return v_url;
 end;

 procedure read_original(p_url varchar2,p_etag varchar2,p_limit number,p_file out blob) is
  v_headers varchar2(4000);
 begin
  if p_etag is null then raise no_data_found; end if;
  v_headers:=json_object('If-Match' value p_etag,'Range' value ('bytes=0-'||to_char(p_limit,'FM999999999')));
  execute immediate q'~declare
   r dbms_cloud_types.resp; h json_object_t; code number; actual_size number; total_size number; file_ blob;
  begin
   r:=dbms_cloud.send_request(credential_name=>'OCI$RESOURCE_PRINCIPAL',uri=>:url,method=>'GET',headers=>:headers);
   code:=dbms_cloud.get_response_status_code(r);
   if code not in (200,206) then raise no_data_found; end if;
   file_:=dbms_cloud.get_response_raw(r);
   actual_size:=dbms_lob.getlength(file_);
   if code=206 then
    h:=dbms_cloud.get_response_headers(r);
    total_size:=to_number(regexp_substr(h.get_string('content-range'),'[0-9]+$') default null on conversion error);
   else total_size:=actual_size;
   end if;
   if total_size is null or actual_size is null or actual_size<>total_size or actual_size not between 1 and :size_limit then
    raise no_data_found;
   end if;
   :contents:=file_;
  end;~' using in p_url,in v_headers,in p_limit,out p_file;
 exception
  when others then
   if sqlcode in (-20403,-20404,-20412,-20416) then raise no_data_found; end if;
   raise;
 end;

 procedure get_batch_zip(p_batch_id number,p_filename out varchar2,p_file out blob) is
  v_base inv_settings.object_base_url%type; v_key inv_batch.object_key%type;
  v_etag inv_batch.etag%type; v_version inv_batch.source_version%type;
 begin
  if inv_ui.permitted('REVIEW')<>1 then raise no_data_found; end if;
  select s.object_base_url,b.object_key,b.etag,b.source_version into v_base,v_key,v_etag,v_version
   from inv_batch b cross join inv_settings s
   where b.batch_id=p_batch_id and s.id=1 and s.object_base_url is not null
     and substr(b.object_key,1,length(s.source_prefix))=s.source_prefix
     and lower(substr(b.object_key,-4))='.zip';
  p_filename:=regexp_substr(v_key,'[^/]+$');
  read_original(object_url(v_base,v_key,v_version),v_etag,48*1024*1024,p_file);
 end;

 procedure get_test_pdf(p_test_id varchar2,p_filename out varchar2,p_file out blob) is
  v_key inv_pdf_test.object_key%type; v_etag inv_pdf_test.object_etag%type;
  v_version inv_pdf_test.object_version%type; v_base inv_settings.object_base_url%type;
 begin
  select p.filename,p.file_data,p.object_key,p.object_etag,p.object_version,s.object_base_url
   into p_filename,p_file,v_key,v_etag,v_version,v_base
   from inv_pdf_test p cross join inv_settings s
   where p.test_id=p_test_id and p.state='DONE' and s.id=1
     and p.actor=upper(sys_context('APEX$SESSION','APP_USER')) and inv_ui.permitted('REVIEW')=1
     and ((p.object_key is null and p.created_at>systimestamp-interval '1' day)
       or (s.object_base_url is not null and substr(p.object_key,1,length(s.source_prefix))=s.source_prefix));
  if v_key is not null then
   read_original(object_url(v_base,v_key,v_version),v_etag,12*1024*1024,p_file);
  end if;
 end;

 function test_page_content(p_test_id varchar2,p_page_no number) return blob is
  v_image blob;
 begin
  if inv_ui.permitted('REVIEW')<>1 then raise_application_error(-20003,'You do not have permission to perform this action.'); end if;
  select g.picture into v_image from inv_test_page g join inv_pdf_test t on t.test_id=g.test_id
   where g.test_id=p_test_id and g.page_no=p_page_no and t.state='DONE'
   and (t.object_key is not null or t.created_at>systimestamp-interval '1' day)
   and t.actor=upper(sys_context('APEX$SESSION','APP_USER'));
  return v_image;
 end;
 procedure check_file(p_file blob,p_filename varchar2,p_extension varchar2,p_limit number,p_magic varchar2) is
 begin
  if inv_ui.permitted('REVIEW')<>1 then raise_application_error(-20003,'You do not have permission to perform this action.'); end if;
  if p_filename is null or length(p_filename)>255 or instr(p_filename,'/')>0 or instr(p_filename,chr(92))>0
     or regexp_like(p_filename,'[[:cntrl:]]') or lower(substr(p_filename,-length(p_extension)))<>p_extension
     or p_file is null or dbms_lob.getlength(p_file) not between 1 and p_limit
     or rawtohex(dbms_lob.substr(p_file,length(p_magic)/2,1))<>p_magic then
   raise_application_error(-20021,'Check the file name, format, and size, then upload it again.');
  end if;
 end;
 function upload_key(p_prefix varchar2,p_id varchar2,p_filename varchar2) return varchar2 is
  v_folder varchar2(120);
  v_key varchar2(4000);
 begin
  v_folder:=substr(trim(both '-' from regexp_replace(p_filename,'[^A-Za-z0-9._-]+','-')),1,80);
  if v_folder is null then v_folder:='document'; end if;
  v_key:=p_prefix||v_folder||'/'||p_id||'/original/'||p_filename;
  if lengthb(v_key)>1024 then raise_application_error(-20021,'The object key is too long. Use a shorter file name.'); end if;
  return v_key;
 end;
 procedure put_original(p_base varchar2,p_key varchar2,p_file blob) is
  v_url varchar2(4000):=object_url(p_base,p_key);
 begin
  execute immediate q'~begin dbms_cloud.put_object(credential_name=>'OCI$RESOURCE_PRINCIPAL',object_uri=>:url,contents=>:contents); end;~'
    using v_url,p_file;
 end;
 procedure submit_zip(p_prefix varchar2,p_filename varchar2,p_file blob,p_object_key out varchar2) is
  v_url varchar2(4000); v_prefix varchar2(512);
 begin
  check_file(p_file,p_filename,'.zip',48*1024*1024,'504B0304');
  select s.object_base_url,r.prefix into v_url,v_prefix from inv_settings s join inv_route r on r.prefix=p_prefix
   where s.id=1 and r.prefix<>s.source_prefix and substr(r.prefix,1,length(s.source_prefix))=s.source_prefix;
  if v_url is null then raise_application_error(-20022,'The source bucket has not been configured.'); end if;
  p_object_key:=upload_key(v_prefix,lower(rawtohex(sys_guid())),p_filename);
  put_original(v_url,p_object_key,p_file);
 end;
 procedure test_pdf(p_filename varchar2,p_file blob,p_test_id out varchar2,p_prefix varchar2 default null) is
  v_url inv_settings.object_base_url%type; v_prefix inv_settings.source_prefix%type;
  v_key inv_pdf_test.object_key%type; v_count number; v_actor inv_operator.username%type; v_catalog number;
 begin
  check_file(p_file,p_filename,'.pdf',12*1024*1024,'255044462D');
  begin
   select s.object_base_url,r.prefix,r.version_id into v_url,v_prefix,v_catalog
    from inv_settings s join inv_route r on r.prefix=p_prefix
    where s.id=1 and r.prefix<>s.source_prefix and substr(r.prefix,1,length(s.source_prefix))=s.source_prefix
    for update of r.version_id;
  exception when no_data_found then raise_application_error(-20011,'Select a source folder with an active template.');
  end;
  if v_url is null then raise_application_error(-20022,'The source bucket has not been configured.'); end if;
  select username into v_actor from inv_operator where username=upper(sys_context('APEX$SESSION','APP_USER')) for update;
  select count(*) into v_count from inv_pdf_test where actor=v_actor
   and state in ('QUEUED','RUNNING') and updated_at>systimestamp-interval '10' minute;
  if v_count>=5 then raise_application_error(-20023,'You have five active PDF tests. Wait for one to finish before starting another.'); end if;
  p_test_id:=lower(rawtohex(sys_guid()));
  v_key:=upload_key(v_prefix,p_test_id,p_filename);
  insert into inv_pdf_test(test_id,actor,version_id,filename,object_key)
   values(p_test_id,v_actor,v_catalog,p_filename,v_key);
  -- The Object Storage event may arrive before PUT returns to APEX.
  commit;
  begin
   put_original(v_url,v_key,p_file);
  exception when others then
   update inv_pdf_test set state='ERROR',stage='ERROR',error_code='upload_unconfirmed',updated_at=systimestamp
    where test_id=p_test_id and state='QUEUED';
   commit;
  end;
 end;
end;
/
create or replace package inv_test_worker authid definer as
 procedure claim(p_id varchar2,p_claim varchar2,p_file out blob,p_template out clob);
 procedure claim_object(p_id varchar2,p_claim varchar2,p_key varchar2,p_etag varchar2,p_version varchar2,p_template out clob);
 procedure stage(p_id varchar2,p_claim varchar2,p_stage varchar2);
 procedure save_page(p_id varchar2,p_claim varchar2,p_page number,p_width number,p_height number,p_image blob,p_total number,p_shown number,p_lines clob,p_method varchar2 default null);
 procedure finish(p_id varchar2,p_claim varchar2,p_result clob,p_error varchar2);
end;
/
create or replace package body inv_test_worker as
 procedure claim(p_id varchar2,p_claim varchar2,p_file out blob,p_template out clob) is
 begin
  update inv_pdf_test set state='RUNNING',stage='READ_PDF',claim_id=p_claim,updated_at=systimestamp
   where test_id=p_id and object_key is null and created_at>systimestamp-interval '1' day
    and (state='QUEUED' or (state='RUNNING' and updated_at<systimestamp-interval '5' minute));
  if sql%rowcount=1 then
   select p.file_data,t.definition into p_file,p_template from inv_pdf_test p join inv_template t on t.version_id=p.version_id
    where p.test_id=p_id;
  end if;
 end;
 procedure claim_object(p_id varchar2,p_claim varchar2,p_key varchar2,p_etag varchar2,p_version varchar2,p_template out clob) is
 begin
  if p_etag is null then return; end if;
  update inv_pdf_test set state='RUNNING',stage='READ_PDF',claim_id=p_claim,updated_at=systimestamp,
   object_etag=p_etag,object_version=p_version,error_code=null
   where test_id=p_id and object_key=p_key
    and (object_etag is null or (object_etag=p_etag and decode(object_version,p_version,1,0)=1))
    and (state='QUEUED' or (state='ERROR' and error_code='upload_unconfirmed')
      or (state='RUNNING' and updated_at<systimestamp-interval '5' minute));
  if sql%rowcount=1 then
   select t.definition into p_template from inv_pdf_test p join inv_template t on t.version_id=p.version_id
    where p.test_id=p_id;
  end if;
 end;
 procedure stage(p_id varchar2,p_claim varchar2,p_stage varchar2) is
 begin
  if p_stage not in ('OCR','EXTRACT_FIELDS','LOCATE_EVIDENCE') then raise_application_error(-20025,'The PDF test stage is invalid.'); end if;
  update inv_pdf_test set stage=p_stage,updated_at=systimestamp where test_id=p_id and claim_id=p_claim and state='RUNNING';
 end;
 procedure finish(p_id varchar2,p_claim varchar2,p_result clob,p_error varchar2) is
 begin
  update inv_pdf_test set state=case when p_error is null then 'DONE' else 'ERROR' end,
   stage=case when p_error is null then 'DONE' else 'ERROR' end,error_code=p_error,
   result_json=p_result,updated_at=systimestamp
   where test_id=p_id and claim_id=p_claim and state='RUNNING';
  if p_error is not null and sql%rowcount=1 then
   update inv_pdf_test set file_data=null where test_id=p_id;
  end if;
 end;
 procedure save_page(p_id varchar2,p_claim varchar2,p_page number,p_width number,p_height number,p_image blob,p_total number,p_shown number,p_lines clob,p_method varchar2 default null) is
  v_id varchar2(32);
 begin
  if dbms_lob.getlength(p_image)>262144 then raise_application_error(-20026,'The page preview exceeds the size limit.'); end if;
  select test_id into v_id from inv_pdf_test where test_id=p_id and state='RUNNING' and claim_id=p_claim for update;
  insert into inv_test_page(test_id,page_no,width_px,height_px,picture,ocr_total,ocr_shown,ocr_lines,text_method)
   values(v_id,p_page,p_width,p_height,p_image,p_total,p_shown,p_lines,p_method);
 exception when no_data_found then null;
 end;
end;
/
create or replace view inv_v_upload_routes as
 select r.prefix,t.name,r.target_key
 from inv_route r join inv_v_active_templates t on t.version_id=r.version_id
 where r.prefix=t.prefix and inv_ui.permitted('REVIEW')=1
/
create or replace view inv_v_test_templates as
 select name,prefix,is_default from inv_v_active_templates where inv_ui.permitted('REVIEW')=1
/
create or replace view inv_v_tests as
 select p.test_id,p.version_id,p.filename,
 case when state in ('QUEUED','RUNNING') and updated_at<systimestamp-interval '10' minute then 'ERROR' else state end state,
 case when state in ('QUEUED','RUNNING') and updated_at<systimestamp-interval '10' minute then 'ERROR' else stage end stage,
 p.created_at,p.updated_at,
 case when state in ('QUEUED','RUNNING') and updated_at<systimestamp-interval '10' minute then 'worker_timeout' else error_code end error_code,
 t.name template_name,
 case when state='DONE' and (p.object_etag is not null
       or (p.file_data is not null and p.created_at>systimestamp-interval '1' day)) then 1 else 0 end has_original,
 p.object_key,
 case when exists (select 1 from json_table(p.result_json,'$[*]' columns (
       field_key varchar2(64) path '$.key', method varchar2(8) path '$.method', status varchar2(12) path '$.status')) j
       join inv_field f on f.version_id=p.version_id and f.field_key=j.field_key
       where (j.method='genai' or j.status in ('ambiguous','invalid'))
         and not exists (select 1 from inv_direct_review a where a.test_id=p.test_id and a.field_key=j.field_key))
      then 1 else 0 end needs_review,
 p.history_hidden_at
 from inv_pdf_test p join inv_template t on t.version_id=p.version_id
 where actor=upper(sys_context('APEX$SESSION','APP_USER')) and inv_ui.permitted('REVIEW')=1

/
create or replace view inv_v_test_pages as
 with pages as (
  select g.test_id,g.page_no,g.width_px,g.height_px,
   coalesce(g.text_method,case when g.ocr_total is null then 'native' else 'ocr' end) method,
   nvl(g.ocr_total,0) fragment_total,g.ocr_shown fragment_shown,
   case when g.ocr_total>g.ocr_shown then 1 else 0 end fragment_truncated
  from inv_test_page g join inv_v_tests v on v.test_id=g.test_id where v.state='DONE'
 )
 select test_id,page_no,width_px,height_px,method,case when method='ocr' then fragment_total else 0 end ocr_total,
  case when method='ocr' then fragment_shown else 0 end ocr_shown,
  case when method='ocr' then fragment_truncated else 0 end ocr_truncated,fragment_total,fragment_shown,fragment_truncated
 from pages
/
create or replace view inv_v_test_fragments as
 select g.test_id,g.page_no,j.fragment_no,j.text_value,j.evidence_box,j.text_truncated,v.method
 from inv_v_test_pages v join inv_test_page g on g.test_id=v.test_id and g.page_no=v.page_no
 cross apply json_table(g.ocr_lines,'$[*]' columns(fragment_no for ordinality,text_value varchar2(500 char) path '$.text',
 evidence_box varchar2(128) format json path '$.box',text_truncated number path '$.cut')) j
/
create or replace view inv_v_test_fields as
 select p.test_id,j.field_key,f.label,j.status,j.original_text,j.normalized_text,j.page_no,j.method,j.evidence,
 j.evidence_box,j.anchor_text,coalesce(a.approved_value,j.normalized_text,j.original_text) effective_value,
 case when a.test_id is not null then 'APROBADO'
      when j.method='genai' or j.status in ('ambiguous','invalid') then 'REVISAR'
      when j.status='found' then 'LEIDO' when j.status='absent' then 'ABSENT' else j.status end review_state,
 case when a.test_id is null and j.status='found' and j.method='genai'
           and trim(coalesce(j.normalized_text,j.original_text)) is not null then 1 else 0 end can_approve
 from inv_v_tests v join inv_pdf_test p on p.test_id=v.test_id
 cross apply json_table(p.result_json,'$[*]' columns (
   field_key varchar2(64) path '$.key',status varchar2(12) path '$.status',original_text varchar2(2000 char) path '$.original',
   normalized_text varchar2(2000 char) path '$.normalized',page_no number path '$.page',method varchar2(8) path '$.method',
   evidence varchar2(250 char) path '$.evidence', evidence_box varchar2(128) format json path '$.box',
   anchor_text varchar2(250 char) path '$.anchor_text')) j
 join inv_field f on f.version_id=p.version_id and f.field_key=j.field_key
 left join inv_direct_review a on a.test_id=p.test_id and a.field_key=j.field_key
/
