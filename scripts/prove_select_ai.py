from pathlib import Path
import argparse
import secrets
import subprocess

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description='Verify Select AI contracts only in the disposable invoice-select-ai-oracle container.')
parser.add_argument('--baseline-schema', type=Path, help='Install this legacy schema before upgrading.')
baseline = parser.parse_args().baseline_schema
owner = 'PROOF_' + secrets.token_hex(4).upper()
pw = 'Aa1_' + secrets.token_hex(14)
def read(path):
    return (root / path).read_text(encoding='utf-8-sig')

sql = f"""
whenever oserror exit failure
whenever sqlerror exit failure rollback
set echo off feedback off heading off verify off define off
set serveroutput on
alter session set container=FREEPDB1;
declare n number;
begin
 select count(*) into n from dba_registry where comp_id='APEX';
 if n<>0 then raise_application_error(-20000,'Use a disposable Oracle Free container without APEX'); end if;
end;
/
create user {owner} identified by {pw} default tablespace users quota unlimited on users;
grant create session, create table, create sequence, create view, create procedure to {owner};
create or replace package proof_session as
 procedure use_session(p_name varchar2,p_session varchar2);
end;
/
create or replace package body proof_session as
 procedure use_session(p_name varchar2,p_session varchar2) is
 begin
  dbms_session.set_context('APEX$SESSION','APP_ID','100');
  dbms_session.set_context('APEX$SESSION','APP_USER',p_name);
  dbms_session.set_context('APEX$SESSION','APP_SESSION',p_session);
 end;
end;
/
create or replace context APEX$SESSION using sys.proof_session;
grant execute on proof_session to {owner};
connect {owner}/{pw}@//localhost:1521/FREEPDB1
set define off
set serveroutput on
"""
if baseline:
    sql += baseline.read_text(encoding='utf-8-sig') + """
insert into inv_settings(id,source_prefix) values(1,'source/');
insert into inv_operator(username,permission) values('OWNER_A','ADMIN');
variable legacy_query_settings number
begin
 select count(*) into :legacy_query_settings from user_tab_columns
  where table_name='INV_QUERY_SETTING' and column_name='MAX_QUESTION_CHARS';
 if :legacy_query_settings=1 then
  execute immediate q'~insert into inv_query_setting(id,enabled,instructions,max_question_chars)
                      values(1,'Y','Existing query instructions',300)~';
 end if;
end;
/
insert into inv_extraction_setting(setting_key,setting_value) values('vision_model','fixture.model');
insert into inv_template(name,version_no,definition) values('Proof',1,'{}');
insert into inv_field values(1,'qa','Fixture','string',1);
insert into inv_pdf_test(test_id,actor,version_id,filename,file_data)
 values('proof','OWNER_A',1,'fixture.pdf',empty_blob());
insert into inv_test_page(test_id,page_no,width_px,height_px,picture) values('proof',1,10,10,empty_blob());
commit;
"""
schema = read('database/schema.sql')
sql += schema + schema
if baseline:
    sql += """
declare n number;
begin
 select count(*) into n from inv_pdf_test p join inv_test_page page on page.test_id=p.test_id
 join inv_field field on field.version_id=p.version_id
 join inv_operator op on op.username=p.actor
 where p.test_id='proof' and p.file_data is not null and field.field_key='qa' and op.active='Y';
 if n<>1 then raise_application_error(-20000,'Adding Select AI changed existing data'); end if;
 select count(*) into n from inv_extraction_setting
 where setting_key='vision_model' and setting_value='fixture.model';
 if n<>1 then raise_application_error(-20000,'Existing extraction setting lost'); end if;
 select count(*) into n from inv_query_setting where id=1 and model_id='xai.grok-4.7'
  and enabled='Y' and instructions='Existing query instructions' and max_question_chars=300;
 if n<>:legacy_query_settings then raise_application_error(-20000,'Upgrading changed existing Select AI settings'); end if;
end;
/
"""
for name in ['api','uploads','query_agent']:
    sql += read(f'database/{name}.sql')
sql += """
declare n number;
begin
 select count(*) into n from user_errors where attribute='ERROR';
 for e in (select name,type,line,text from user_errors where attribute='ERROR') loop
   dbms_output.put_line(e.name||' '||e.type||' line '||e.line||' '||e.text);
 end loop;
 if n<>0 then raise_application_error(-20000,'Oracle compilation errors'); end if;
end;
/
"""
if not baseline:
    sql += read('tests/sql/query_agent.sql')
sql += "\nprompt LOCAL ORACLE PASS\nexit success\n"
result = subprocess.run(['docker','exec','-i','invoice-select-ai-oracle','sqlplus','-L','-s','/','as','sysdba'],
                        input=sql.encode('utf-8'),capture_output=True)
print((result.stdout+result.stderr).decode('utf-8',errors='replace').replace(pw,'[redacted]').strip())
raise SystemExit(result.returncode)
