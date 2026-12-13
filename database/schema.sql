create table if not exists inv_operator (
 username varchar2(255) primary key, permission varchar2(10) not null check(permission in ('ADMIN','REVIEW')),
 active char(1) default 'Y' not null constraint inv_operator_active_ck check(active in ('Y','N')),
 check(username=upper(username))
)
/
declare
 n number;
begin
 select count(*) into n from user_tab_columns where table_name='INV_OPERATOR' and column_name='ACTIVE';
 if n=0 then
  execute immediate q'~alter table inv_operator add (
   active char(1) default 'Y' not null constraint inv_operator_active_ck check(active in ('Y','N')))~';
 end if;
end;
/
create table if not exists inv_query_setting (
 id number primary key check(id=1),
 enabled char(1) default 'N' not null check(enabled in ('Y','N')),
 instructions varchar2(2000 char),
 model_id varchar2(30) default 'xai.grok-4.7' not null constraint inv_query_setting_model_ck
  check(model_id in ('xai.grok-4.7','xai.grok-4.3')),
 max_question_chars number default 500 not null constraint inv_query_setting_max_chars_ck
  check(max_question_chars=trunc(max_question_chars) and max_question_chars between 1 and 1000),
 updated_at timestamp with time zone default systimestamp not null
)
/
declare
 n number;
begin
 select count(*) into n from user_tab_columns where table_name='INV_QUERY_SETTING' and column_name='MAX_QUESTION_CHARS';
 if n=0 then
  execute immediate 'alter table inv_query_setting add (
   max_question_chars number default 500 not null constraint inv_query_setting_max_chars_ck
    check(max_question_chars=trunc(max_question_chars) and max_question_chars between 1 and 1000))';
 end if;
end;
/
declare
 n number;
begin
 select count(*) into n from user_tab_columns where table_name='INV_QUERY_SETTING' and column_name='MODEL_ID';
 if n=0 then
  execute immediate q'~alter table inv_query_setting add (
   model_id varchar2(30) default 'xai.grok-4.7' not null constraint inv_query_setting_model_ck
    check(model_id in ('xai.grok-4.7','xai.grok-4.3')))~';
 end if;
end;
/
create table if not exists inv_query_memory (
 username varchar2(255) not null references inv_operator on delete cascade,
 app_session varchar2(40) not null,
 permission varchar2(10) not null check(permission in ('ADMIN','REVIEW')),
 filters varchar2(500 char) not null check(filters is json strict with unique keys),
 revision number default 0 not null,
 updated_at timestamp with time zone default systimestamp not null,
 primary key(username,app_session)
)
/
create index if not exists inv_query_memory_date_ix on inv_query_memory(updated_at)
/
create table if not exists inv_dashboard (
 dashboard_id number generated always as identity primary key,
 owner_username varchar2(255) not null references inv_operator on delete cascade,
 name varchar2(100 char) not null,
 created_at timestamp with time zone default systimestamp not null,
 updated_at timestamp with time zone default systimestamp not null
)
/
create unique index if not exists inv_dashboard_owner_name_uq on inv_dashboard(owner_username,upper(trim(name)))
/
create table if not exists inv_dashboard_tile (
 tile_id number generated always as identity primary key,
 dashboard_id number not null references inv_dashboard on delete cascade,
 title varchar2(100 char) not null,
 presentation varchar2(5) not null check(presentation in ('bar','pie','table','total')),
 captured_permission varchar2(10) not null check(captured_permission in ('ADMIN','REVIEW')),
 filters varchar2(500 char) not null check(filters is json strict with unique keys),
 display_order number check(display_order>0 and display_order=trunc(display_order)),
 column_span number default 1 not null check(column_span in (1,2)),
 row_span number default 1 not null check(row_span in (1,2)),
 grid_column number,
 grid_row number,
 created_at timestamp with time zone default systimestamp not null,
 constraint inv_dashboard_tile_grid_ck check(
  (grid_column is null and grid_row is null) or
  (grid_column is not null and grid_row is not null and
   grid_column between 1 and 3 and grid_column=trunc(grid_column) and
   grid_row between 1 and 40 and grid_row=trunc(grid_row)))
)
/
declare
 n number;
begin
 select count(*) into n from user_tab_columns where table_name='INV_DASHBOARD_TILE' and column_name='DISPLAY_ORDER';
 if n=0 then
  execute immediate 'alter table inv_dashboard_tile add (
   display_order number check(display_order>0 and display_order=trunc(display_order)),
   column_span number default 1 not null check(column_span in (1,2)),
   row_span number default 1 not null check(row_span in (1,2)))';
 end if;
end;
/
declare
 n number;
begin
 select count(*) into n from user_tab_columns where table_name='INV_DASHBOARD_TILE' and column_name='GRID_COLUMN';
 if n=0 then
  execute immediate 'alter table inv_dashboard_tile add (grid_column number,grid_row number)';
 end if;
 select count(*) into n from user_constraints where constraint_name='INV_DASHBOARD_TILE_GRID_CK' and table_name='INV_DASHBOARD_TILE';
 if n=0 then
  execute immediate 'alter table inv_dashboard_tile add constraint inv_dashboard_tile_grid_ck check(
   (grid_column is null and grid_row is null) or
   (grid_column is not null and grid_row is not null and
    grid_column between 1 and 3 and grid_column=trunc(grid_column) and
    grid_row between 1 and 40 and grid_row=trunc(grid_row)))';
 end if;
end;
/
create index if not exists inv_dashboard_tile_order_ix on inv_dashboard_tile(dashboard_id,tile_id)
/
create table if not exists inv_dashboard_tile_snapshot (
 tile_id number primary key references inv_dashboard_tile on delete cascade,
 permission varchar2(10) not null check(permission in ('ADMIN','REVIEW')),
 result_rows clob not null check(result_rows is json strict with unique keys),
 query_sql varchar2(2000 char) not null,
 refreshed_at timestamp with time zone default systimestamp not null
)
/
create table if not exists inv_settings (
 id number primary key check(id=1), invoke_url varchar2(2048), source_prefix varchar2(512) not null,
 object_base_url varchar2(2048), deployment_compartment_id varchar2(255),
 vision_model_inventory clob check(vision_model_inventory is json strict),
 templates_seeded number(1) default 0 not null check(templates_seeded in (0,1))
)
/
create table if not exists inv_extraction_setting (
 setting_key varchar2(24) primary key
  check(setting_key in ('vision_enabled','vision_model')),
 setting_value varchar2(255) not null,
 check(setting_key<>'vision_enabled' or setting_value in ('Y','N'))
)
/
create table if not exists inv_template (
 version_id number generated always as identity primary key,
 name varchar2(100) not null, version_no number not null, definition clob not null check(definition is json strict with unique keys),
 created_at timestamp with time zone default systimestamp not null,
 constraint inv_template_version unique(name,version_no)
)
/
create table if not exists inv_field (
 version_id number references inv_template not null, field_key varchar2(64) not null,
 label varchar2(200) not null, data_type varchar2(12) not null check(data_type in ('string','date','currency')),
 required_flag number(1) not null check(required_flag in (0,1)),
 primary key(version_id,field_key)
)
/
create table if not exists inv_target (
 target_key varchar2(64) primary key, title varchar2(200) not null
)
/
create table if not exists inv_route (
 prefix varchar2(512) primary key, version_id number references inv_template not null,
 target_key varchar2(64) references inv_target not null
)
/
create table if not exists inv_batch (
 batch_id number generated always as identity primary key, object_key varchar2(1024 byte) not null,
 etag varchar2(128) not null, source_version varchar2(256), route_prefix varchar2(512) not null,
 target_key varchar2(64) references inv_target not null, version_id number references inv_template not null,
 generation number default 1 not null, expected_docs number, error_code varchar2(80),
 state varchar2(12) default 'RUNNING' not null check(state in ('RUNNING','DONE','REVIEW','ERROR')),
 created_at timestamp with time zone default systimestamp not null,
 history_hidden_at timestamp with time zone, history_hidden_by varchar2(255),
 unique(batch_id,version_id)
)
/
create unique index if not exists inv_batch_revision_uq on inv_batch
 (object_key,case when source_version is not null then 'v:'||source_version else 'e:'||etag end)
/
create table if not exists inv_document (
 document_id number generated always as identity primary key, batch_id number not null, version_id number not null,
 member_name varchar2(1024 byte) not null, unique(batch_id,member_name), unique(document_id,version_id),
 foreign key(batch_id,version_id) references inv_batch(batch_id,version_id)
)
/
create table if not exists inv_run (
 run_id number generated always as identity primary key, document_id number not null, version_id number not null,
 generation number not null, extractor_version varchar2(80) not null,
 created_at timestamp with time zone default systimestamp not null, error_code varchar2(80),
 unique(document_id,generation), unique(run_id,version_id),
 foreign key(document_id,version_id) references inv_document(document_id,version_id)
)
/
create table if not exists inv_result (
 result_id number generated always as identity primary key, run_id number not null, version_id number not null,
 field_key varchar2(64) not null, status varchar2(12) not null check(status in ('found','absent','ambiguous','invalid')),
 original_text varchar2(2000 char), normalized_text varchar2(2000 char), amount number, currency_code varchar2(3),
 page_no number, method varchar2(8) constraint inv_result_source_method check(method in ('native','ocr','genai')), evidence varchar2(250 char),
 unique(run_id,field_key), foreign key(run_id,version_id) references inv_run(run_id,version_id),
 foreign key(version_id,field_key) references inv_field(version_id,field_key)
)
/
declare
 n number;
begin
 select count(*) into n from user_constraints where table_name='INV_RESULT' and constraint_name='INV_RESULT_SOURCE_METHOD';
 if n=0 then
  execute immediate q'~alter table inv_result add constraint inv_result_source_method check(method in ('native','ocr','genai'))~';
 end if;
 for old in (select constraint_name from user_constraints
    where table_name='INV_RESULT' and constraint_type='C'
      and constraint_name<>'INV_RESULT_SOURCE_METHOD' and upper(search_condition_vc) like '%METHOD IN%') loop
  execute immediate 'alter table inv_result drop constraint '||dbms_assert.simple_sql_name(old.constraint_name);
 end loop;
end;
/
create table if not exists inv_review (
 review_id number generated always as identity primary key, result_id number references inv_result not null,
 approved_value varchar2(2000 char) not null, reason varchar2(500 char) not null, actor varchar2(255) not null,
 created_at timestamp with time zone default systimestamp not null
)
/
create index if not exists inv_batch_state_ix on inv_batch(state,created_at)
/
create index if not exists inv_review_result_ix on inv_review(result_id,review_id)
/
declare
 n number;
begin
 select count(*) into n from user_tab_columns where table_name='INV_SETTINGS' and column_name='OBJECT_BASE_URL';
 if n=0 then execute immediate 'alter table inv_settings add object_base_url varchar2(2048)'; end if;
 select count(*) into n from user_tab_columns where table_name='INV_SETTINGS' and column_name='DEPLOYMENT_COMPARTMENT_ID';
 if n=0 then execute immediate 'alter table inv_settings add deployment_compartment_id varchar2(255)'; end if;
 select count(*) into n from user_tab_columns where table_name='INV_SETTINGS' and column_name='VISION_MODEL_INVENTORY';
 if n=0 then execute immediate 'alter table inv_settings add vision_model_inventory clob check(vision_model_inventory is json strict)'; end if;
 select count(*) into n from user_tab_columns where table_name='INV_SETTINGS' and column_name='TEMPLATES_SEEDED';
 if n=0 then execute immediate 'alter table inv_settings add templates_seeded number(1) default 0 not null check(templates_seeded in (0,1))'; end if;
end;
/
create table if not exists inv_doc_checkpoint (
 document_id number references inv_document not null, generation number not null,
 started_at timestamp with time zone default systimestamp not null, finished_at timestamp with time zone,
 primary key(document_id,generation)
)
/
create table if not exists inv_pdf_test (
 test_id varchar2(32) primary key, actor varchar2(255) not null,
 version_id number references inv_template not null, filename varchar2(255 char) not null,
 file_data blob, result_json clob check(result_json is json strict), claim_id varchar2(32),
 object_key varchar2(1024 byte), object_etag varchar2(128), object_version varchar2(256),
 state varchar2(10) default 'QUEUED' not null check(state in ('QUEUED','RUNNING','DONE','ERROR')),
 stage varchar2(20) default 'QUEUED' not null, error_code varchar2(80),
 created_at timestamp with time zone default systimestamp not null, updated_at timestamp with time zone default systimestamp not null,
 history_hidden_at timestamp with time zone, history_hidden_by varchar2(255)
)
/
declare
 n number;
begin
 select count(*) into n from user_tab_columns where table_name='INV_PDF_TEST' and column_name='OBJECT_KEY';
 if n=0 then execute immediate 'alter table inv_pdf_test add (object_key varchar2(1024 byte),object_etag varchar2(128),object_version varchar2(256))'; end if;
end;
/
create unique index if not exists inv_pdf_test_object_uq on inv_pdf_test(object_key)
/
create index if not exists inv_test_actor_ix on inv_pdf_test(actor,created_at)
/
create table if not exists inv_direct_review (
 test_id varchar2(32) references inv_pdf_test on delete cascade not null,
 field_key varchar2(64) not null,
 decision varchar2(8) not null check(decision in ('APPROVE','CORRECT')),
 approved_value varchar2(2000 char) not null, reason varchar2(500 char), actor varchar2(255) not null,
 created_at timestamp with time zone default systimestamp not null,
 primary key(test_id,field_key), check(decision='APPROVE' or reason is not null)
)
/
declare
 n number;
begin
 select count(*) into n from user_tab_columns where table_name='INV_BATCH' and column_name='HISTORY_HIDDEN_AT';
 if n=0 then
  execute immediate 'alter table inv_batch add (history_hidden_at timestamp with time zone,history_hidden_by varchar2(255))';
 end if;
 select count(*) into n from user_tab_columns where table_name='INV_PDF_TEST' and column_name='HISTORY_HIDDEN_AT';
 if n=0 then
  execute immediate 'alter table inv_pdf_test add (history_hidden_at timestamp with time zone,history_hidden_by varchar2(255))';
 end if;
end;
/
create table if not exists inv_test_page (
 test_id varchar2(32) references inv_pdf_test on delete cascade not null,
 page_no number not null check(page_no between 1 and 64),
 width_px number not null check(width_px between 1 and 1280), height_px number not null check(height_px between 1 and 1280),
 picture blob not null,
 ocr_total number, ocr_shown number default 0 not null, ocr_lines clob check(ocr_lines is json strict),
 text_method varchar2(6) check(text_method in ('native','ocr')),
 primary key(test_id,page_no)
)
/
declare
 n number;
begin
 select count(*) into n from user_tab_columns where table_name='INV_TEST_PAGE' and column_name='OCR_LINES';
 if n=0 then execute immediate 'alter table inv_test_page add (ocr_total number,ocr_shown number default 0 not null,ocr_lines clob check(ocr_lines is json strict))'; end if;
 select count(*) into n from user_tab_columns where table_name='INV_TEST_PAGE' and column_name='TEXT_METHOD';
 if n=0 then execute immediate q'~alter table inv_test_page add (text_method varchar2(6) check(text_method in ('native','ocr')))~'; end if;
end;
/

