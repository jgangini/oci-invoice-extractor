"""Run the shipped APEX markup and scripts with deterministic AJAX responses in Chromium."""

import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apex/app"
FILES = APP / "shared-components/static-files"
BROWSER = shutil.which("chromium") or shutil.which("google-chrome") or next(
    (str(p) for var in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(var)
     for p in [Path(os.environ[var]) / "Microsoft/Edge/Application/msedge.exe"] if p.is_file()), None)


def global_markup():
    page = (APP / "pages/p00000-global-page.apx").read_text(encoding="utf8")
    return re.search(r"```html\n(.*?)\n\s*```", page, re.S)[1]


def query_launcher_markup():
    page = (APP / "pages/p00000-global-page.apx").read_text(encoding="utf8")
    launcher = page.split("    region query_launcher (", 1)[1]
    return re.search(r"```html\n(.*?)\n\s*```", launcher, re.S)[1]


class ProcessingHistoryTest(unittest.TestCase):
    def test_history_preserves_pdf_owner_and_keeps_durable_originals_after_24_hours(self):
        page = (APP / "pages/p00001-lotes.apx").read_text(encoding="utf8")
        query = page.split("```sql\n", 1)[1].split("```", 1)[0].strip()
        query = query.replace(
            "apex_page.get_url(p_page => 2, p_clear_cache => '2', p_items => 'P2_BATCH', p_values => to_char(batch_id))",
            "batch_url(batch_id)",
        ).replace(
            "apex_page.get_url(p_page => 8, p_request => 'DOWNLOAD', p_items => 'P8_TEST_ID', p_values => pdf_id)",
            "pdf_url(pdf_id)",
        ).replace(
            "apex_page.get_url(p_page => 8, p_request => 'DOWNLOAD_ZIP', p_items => 'P8_BATCH_ID', p_values => to_char(batch_id))",
            "zip_url(batch_id)",
        ).replace("inv_data.inv_ui.permitted('ADMIN')", "is_admin()")
        views = (ROOT / "database/uploads.sql").read_text(encoding="utf8")
        pdf_view = views.split("create or replace view inv_v_tests as\n", 1)[1].split("\n/", 1)[0]
        pdf_view = (pdf_view.replace("inv_ui.permitted('REVIEW')", "permitted()")
                    .replace("systimestamp-interval '10' minute", "'2026-12-11 11:50:00'")
                    .replace("systimestamp-interval '1' day", "'2026-12-10 12:00:00'"))
        pdf_view = re.sub(r"json_table\(p\.result_json,.*?\)\) j", "json_each(p.result_json) j", pdf_view, flags=re.S)
        for column, key in (("field_key", "key"), ("method", "method"), ("status", "status")):
            pdf_view = pdf_view.replace(f"j.{column}", f"json_extract(j.value, '$.{key}')")

        with sqlite3.connect(":memory:") as db:
            actor = "Alice"
            allowed = True
            admin = True
            db.create_function("sys_context", 2, lambda *_: actor)
            db.create_function("permitted", 0, lambda: int(allowed))
            db.create_function("is_admin", 0, lambda: int(admin))
            db.create_function("to_char", 1, lambda value: str(value) if value is not None else None)
            db.create_function("initcap", 1, str.title)
            db.create_function("instr", 3, lambda value, token, _: value.rfind(token) + 1)
            db.create_function("batch_url", 1, lambda batch_id: f"batch:{batch_id}")
            db.create_function("pdf_url", 1, lambda pdf_id: f"pdf:{pdf_id}")
            db.create_function("zip_url", 1, lambda batch_id: f"zip:{batch_id}")
            db.executescript("""
                create table apex_collections(collection_name, seq_id, c001, blob001);
                insert into apex_collections values ('INV_UI_TEST', 1, 'f', x'25504446');
                attach ':memory:' as inv_data;
                create table inv_data.inv_batch(batch_id, object_key, target_key, version_id, state, processed_docs, expected_docs, created_at);
                create table inv_data.inv_pdf_test(test_id, version_id, filename, state, stage, created_at, updated_at, error_code, actor, file_data, object_key, object_etag);
                create table inv_data.inv_template(version_id, name);
                create table inv_data.inv_field(version_id, field_key);
                create table inv_data.inv_direct_review(test_id, field_key);
                insert into inv_data.inv_field values(1, 'qa_ref');
                create view inv_data.inv_v_batches as
                    select b.*, t.name as template_name from inv_batch b
                      join inv_template t on t.version_id = b.version_id where permitted()=1;
                insert into inv_data.inv_template values (1, 'Invoice Catalog'), (2, 'Archived Billing');
                insert into inv_data.inv_batch values
                    (8, 'source/invoices.zip', 'FACTURAS', 2, 'DONE', 4, 4, '2026-12-11 11:00:00');
                insert into inv_data.inv_pdf_test values
                    ('a',1,'invoice.pdf','DONE','DONE','2026-12-11 11:46:00','2026-12-11 11:49:00',NULL,'ALICE',x'25504446',NULL,NULL),
                    ('b',1,'other-user.pdf','DONE','DONE','2026-12-11 11:47:00','2026-12-11 11:49:00',NULL,'BOB',x'25504446',NULL,NULL),
                    ('c',1,'expired.pdf','DONE','DONE','2026-12-10 11:59:00','2026-12-10 12:00:00',NULL,'ALICE',x'25504446',NULL,NULL),
                    ('d',1,'timeout.pdf','RUNNING','RUNNING','2026-12-11 11:35:00','2026-12-11 11:40:00',NULL,'ALICE',x'25504446',NULL,NULL),
                    ('e',1,'removed.pdf','DONE','DONE','2026-12-11 11:34:00','2026-12-11 11:38:00',NULL,'ALICE',NULL,NULL,NULL),
                    ('f',1,'session.pdf','DONE','DONE','2026-12-11 11:33:00','2026-12-11 11:37:00',NULL,'ALICE',NULL,NULL,NULL),
                    ('g',1,'persistent.pdf','DONE','DONE','2026-12-01 12:00:00','2026-12-01 12:10:00',NULL,'ALICE',NULL,
                     'source/persistent.pdf/receipt/original/persistent.pdf','etag-1');
                alter table inv_data.inv_pdf_test add result_json text;
                alter table inv_data.inv_pdf_test add history_hidden_at text;
                alter table inv_data.inv_batch add history_hidden_at text;
                update inv_data.inv_pdf_test set result_json='[{"key":"qa_ref","method":"genai"}]' where test_id='f';
            """)
            db.execute("create view inv_data.inv_v_tests as " + pdf_view)
            def history(search=None, status=None):
                return db.execute(query, {"P1_SEARCH": search, "P1_STATUS": status}).fetchall()

            self.assertEqual([row[:12] for row in history()], [
                ("invoice.pdf", "Direct", "Complete", "1 / 1", "Invoice Catalog", "2026-12-11 11:46:00", "DONE", 1, 1,
                 None, "pdf:a", "invoice.pdf"),
                ("timeout.pdf", "Direct", "Error", "0 / 1", "Invoice Catalog", "2026-12-11 11:35:00", "ERROR", 2, 1,
                 None, None, "timeout.pdf"),
                ("removed.pdf", "Direct", "Complete", "1 / 1", "Invoice Catalog", "2026-12-11 11:34:00", "DONE", 3, 1,
                 None, None, "removed.pdf"),
                ("session.pdf", "Direct", "Needs review", "1 / 1", "Invoice Catalog", "2026-12-11 11:33:00", "REVIEW", 4, 1,
                 None, "pdf:f", "session.pdf"),
                ("source/invoices.zip", "Batch", "Complete", "4 / 4", "Archived Billing", "2026-12-11 11:00:00", "DONE", 5, 1,
                 "batch:8", "zip:8", "invoices.zip"),
                ("expired.pdf", "Direct", "Complete", "1 / 1", "Invoice Catalog", "2026-12-10 11:59:00", "DONE", 6, 1,
                 None, None, "expired.pdf"),
                ("source/persistent.pdf/receipt/original/persistent.pdf", "Direct", "Complete", "1 / 1", "Invoice Catalog",
                 "2026-12-01 12:00:00", "DONE", 7, 1, None, "pdf:g", "persistent.pdf"),
            ])
            self.assertEqual([row[-1] for row in history()], ["a", None, "e", "f", None, "c", "g"])
            self.assertEqual([row[0] for row in history("  billing  ", "DONE")], ["source/invoices.zip"])
            self.assertEqual([row[0] for row in history("error", "ERROR")], ["timeout.pdf"])
            self.assertEqual([row[0] for row in history("session", "REVIEW")], ["session.pdf"])
            self.assertEqual([row[0] for row in history("source/persistent.pdf", "DONE")],
                             ["source/persistent.pdf/receipt/original/persistent.pdf"])
            self.assertEqual(history("billing", "ERROR"), [])
            self.assertEqual(history("%"), [])
            for field_status in ("ambiguous", "invalid"):
                db.execute("update inv_data.inv_pdf_test set result_json=? where test_id='e'",
                           (json.dumps([{"key": "qa_ref", "status": field_status, "method": "native"}]),))
                self.assertEqual(history("removed.pdf", "REVIEW")[0][2], "Needs review")
            db.execute("insert into inv_data.inv_direct_review values ('f', 'qa_ref')")
            self.assertEqual(history("session.pdf", "DONE")[0][2], "Complete")
            self.assertEqual(history("billing", "DONE")[0][-2], "Batch:8")
            self.assertEqual(history("invoice.pdf", "DONE")[0][-2], "Direct:a")
            admin = False
            self.assertTrue(all(row[-2] is None for row in history()))
            db.execute("update inv_data.inv_pdf_test set history_hidden_at='2026-12-12' where test_id='a'")
            self.assertEqual(history("invoice.pdf", "DONE"), [])
            self.assertEqual(db.execute("select file_data from inv_data.inv_pdf_test where test_id='a'").fetchone()[0], b"%PDF")
            actor = "Bob"
            self.assertEqual([row[0] for row in history()], ["other-user.pdf", "source/invoices.zip"])
            self.assertEqual(history("persistent.pdf"), [])
            allowed = False
            self.assertEqual(history(), [])

    @unittest.skipUnless(BROWSER, "A local Chromium browser is required for the history layout test")
    def test_history_scrolls_only_rows_and_marks_literal_matches(self):
        page = (APP / "pages/p00001-lotes.apx").read_text(encoding="utf8")
        css = re.search(r"```css\n(.*?)\n\s*```", page, re.S)[1]
        script = re.search(r"```javascript\n(.*?)\n\s*```", page, re.S)[1]
        toolbar = re.search(r"```html\n(.*?)\n\s*```", page, re.S)[1]
        fixture = """
        <style>
          body { margin: 0; font: 16px sans-serif; }
          .t-Body-contentInner { padding: 16px; }
          .t-Body-main { padding-block-end: 44px; }
          .inv-processing-history { margin-bottom: 16px; padding: 16px; }
          #t_Footer { position: fixed; inset: auto 0 0; height: 40px; }
        </style>
        <div class="t-Body-main"><main class="t-Body-contentInner">
        """ + toolbar + """
        <section id="R6405577465332370" class="inv-processing-history">
          <div class="t-Region-header"><h2>Executions</h2><div class="t-Region-headerItems--buttons"></div></div>
          <div class="t-Report-wrap">
            <div class="t-Report-tableWrap">
              <table class="t-Report-report">
                <thead><tr><th id="FILE_NAME">File</th><th id="TEMPLATE_NAME">Template</th><th>Actions</th></tr></thead>
                <tbody><tr><td headers="FILE_NAME"><span class="inv-history-path"
                  data-path="source/Group[1]/invoice&lt;draft&gt;.pdf">source/Group[1]/invoice&lt;draft&gt;.pdf</span></td>
                  <td headers="TEMPLATE_NAME">Billing</td><td><button class="inv-history-action" type="button" data-direct-test="abcdef" data-filename="demo.pdf">Open</button>
                  <button type="button" data-delete-execution="Direct:abcdef" data-filename="demo.pdf">Delete</button></td></tr></tbody>
              </table>
            </div>
            <table class="t-Report-pagination"><tbody><tr><td>1 - 20</td></tr></tbody></table>
          </div>
        </section></main></div><footer id="t_Footer">Footer</footer>
        """
        setup = """
        const report = document.querySelector(".inv-processing-history");
        const scroller = report.querySelector(".t-Report-tableWrap");
        const pagination = report.querySelector(".t-Report-pagination");
        const heading = report.querySelector("#TEMPLATE_NAME");
        const file = report.querySelector(".inv-history-path");
        const values = { P1_SEARCH:"", P1_STATUS:"" };
        let refreshes = 0, removals = [], fieldLoads = [], decisions = [];
        const extracted = [
          {FIELD_KEY: "reference", LABEL: "Reference", EFFECTIVE_VALUE: "QA-1", METHOD: "genai", REVIEW_STATE: "REVISAR", CAN_APPROVE: 1},
          {FIELD_KEY: "total", LABEL: "Total", EFFECTIVE_VALUE: "QA-2", METHOD: "genai", REVIEW_STATE: "REVISAR", CAN_APPROVE: 1},
          {FIELD_KEY: "date", LABEL: "Date", EFFECTIVE_VALUE: "2026-12-11", METHOD: "native", REVIEW_STATE: "LEIDO", CAN_APPROVE: 0},
        ];
        const apex = {
          item: id => ({ getValue: () => values[id], setValue: value => values[id] = value }),
          region: id => id === report.id ? {
            refresh: () => { refreshes++; report.dispatchEvent(new Event("apexafterrefresh")); }
          } : null,
          jQuery: element => ({ on: (event, handler) => element.addEventListener(event, handler) }),
          server: { process: async (name, args) => {
            if (name === "LOAD_DIRECT_FIELDS") {
              fieldLoads.push(args.x01);
              return {filename: "demo.pdf", items: extracted};
            }
            if (name === "SAVE_DIRECT_REVIEW") {
              decisions.push(args);
              const field = extracted.find(item => item.FIELD_KEY === args.x02);
              if (args.x03 === "CORRECT") field.EFFECTIVE_VALUE = args.x04;
              field.REVIEW_STATE = "APROBADO";
              return {code: "saved"};
            }
            removals.push([name, args]); return {removed: true};
          } },
          message: {showPageSuccess() {}},
        };
        """
        checks = r"""
        (async () => { try {
          const check = (passed, description) => { if (!passed) throw Error(description); };
          const controls = report.querySelector(".t-Region-headerItems--buttons [role=search]");
          const searchButton = controls.querySelector("#inv-execution-apply");
          const clear = controls.querySelector("#inv-execution-clear");
          check(searchButton.classList.contains("t-Button--hot") && searchButton.querySelector("svg") &&
                searchButton.previousElementSibling === clear && clear.previousElementSibling.id === "inv-execution-search" &&
                searchButton.parentElement.previousElementSibling.id === "inv-execution-status",
                "status appears before the search input and the icon-only native hot action");
          check(scroller.scrollHeight === scroller.clientHeight, "one row should fit without vertical overflow");
          check(file.textContent === "source/\nGroup[1]/\ninvoice<draft>.pdf", "preserve the path with breaks after slashes");
          check(getComputedStyle(report.querySelector(".inv-history-action")).color === "rgb(41, 39, 36)", "dark gray actions");
          const tbody = report.querySelector("tbody");
          for (let i = 0; i < 25; i++) tbody.append(tbody.firstElementChild.cloneNode(true));
          check(scroller.scrollHeight > scroller.clientHeight, "many rows should scroll");
          const trackStart = getComputedStyle(scroller, "::-webkit-scrollbar-track").marginTop;
          check(Math.abs(parseFloat(trackStart) - heading.getBoundingClientRect().height) <= 1,
            "vertical scroll track starts below the header: " + trackStart);
          check(getComputedStyle(scroller).borderBlockEndWidth === "1px", "visible division at bottom of table");
          scroller.style.inlineSize = "620px";
          scroller.scrollLeft = 100;
          check(scroller.scrollWidth > scroller.clientWidth && scroller.scrollLeft === 100,
            "horizontal scroll when the columns exceed the table width");
          scroller.style.removeProperty("inline-size");
          check(document.scrollingElement.scrollHeight === innerHeight, "the fixed footer must not cause document overflow");
          const headerTop = heading.getBoundingClientRect().top;
          const paginationTop = pagination.getBoundingClientRect().top;
          scroller.scrollTop = 150;
          check(scroller.scrollTop === 150 && heading.getBoundingClientRect().top === headerTop, "sticky column heading");
          check(pagination.getBoundingClientRect().top === paginationTop &&
            pagination.getBoundingClientRect().bottom < document.querySelector("footer").getBoundingClientRect().top,
            "pagination is outside the rows and above the footer");
          document.querySelector("#inv-execution-search").value = "Group[1]/";
          document.querySelector("#inv-execution-search").dispatchEvent(new Event("input"));
          check(!clear.hidden && clear.querySelector("svg"), "clear button appears while typing");
          document.querySelector("#inv-execution-apply").click();
          check(refreshes === 1 && values.P1_SEARCH === "Group[1]/", "search updates the report");
          const match = file.querySelector("mark");
          check(match?.textContent === "Group[1]/\n" && getComputedStyle(match).backgroundColor === "rgb(255, 226, 107)",
            "literal matches appear on yellow");
          check(!file.querySelector("draft"), "path names are plain text");
          const status = document.querySelector("#inv-execution-status");
          status.value = "DONE";
          status.dispatchEvent(new Event("change"));
          check(refreshes === 2 && values.P1_STATUS === "DONE", "status change updates the report");
          const search = document.querySelector("#inv-execution-search");
          search.value = "Billing";
          search.dispatchEvent(new KeyboardEvent("keydown", {key:"Enter", cancelable:true}));
          check(refreshes === 3 && report.querySelector("td[headers='TEMPLATE_NAME'] mark")?.textContent === "Billing",
            "Enter submits the search and matches the template");
          search.focus();
          const searchStyle = getComputedStyle(search);
          check(searchStyle.outlineStyle === "none" || (searchStyle.outlineOffset === "-2px" &&
            searchStyle.outlineColor === "rgb(138, 117, 100)"), "search has no outside focus ring");
          status.focus();
          check(getComputedStyle(status).outlineOffset === "-2px" || getComputedStyle(status).outlineStyle === "none",
            "status has no outside focus ring");
          const url = location.href;
          const viewport = scroller.getBoundingClientRect();
          const eye = [...report.querySelectorAll("[data-direct-test]")].find(button => {
            const box = button.getBoundingClientRect();
            return box.top > viewport.top + 50 && box.bottom < viewport.bottom;
          });
          eye.focus({preventScroll: true});
          eye.click();
          await Promise.resolve();
          const detail = document.getElementById("inv-fields-dialog");
          check(detail.open && detail.textContent.includes("QA-1") && detail.textContent.includes("Needs review") &&
            fieldLoads.join() === "abcdef", "Direct fields load inside Executions");
          detail.querySelector("[data-dialog-close]").click();
          check(!detail.open && document.activeElement === eye && location.href === url && search.value === "Billing" &&
            status.value === "DONE" && scroller.scrollTop === 150, "closing returns focus and preserves filtered history");
          await new Promise(resolve => setTimeout(resolve, 0));
          eye.click();
          await Promise.resolve();
          const actions = () => [...detail.querySelectorAll("tbody button")];
          check(actions().length === 2 && !detail.querySelector('[aria-label="Review Date"]'), "review is available only for pending fields");
          actions()[0].click();
          const review = document.querySelector("#inv-direct-review");
          check(review.open && review.querySelector("[data-suggestion]").textContent === "QA-1", "approval shows the exact suggestion");
          review.querySelector("[data-approve]").click();
          for (let i = 0; i < 3; i++) await Promise.resolve();
          check(!review.open && actions().length === 1 && decisions[0].x03 === "APPROVE" && decisions[0].x04 === "" &&
            detail.textContent.includes("Approved"), "approve sends a decision and reloads the field");
          actions()[0].click();
          review.querySelector("[data-correct]").click();
          const correction = review.querySelector("form");
          check(!correction.hidden && correction.elements.value.value === "QA-2", "correction starts with the suggested value");
          correction.elements.value.value = "QA-CORRECTED";
          correction.elements.reason.value = "Confirmed visually";
          correction.requestSubmit();
          check(correction.elements.value.readOnly && correction.elements.reason.readOnly, "changes are protected during the save");
          for (let i = 0; i < 3; i++) await Promise.resolve();
          check(!review.open && actions().length === 0 && decisions[1].x03 === "CORRECT" &&
            decisions[1].x04 === "QA-CORRECTED" && decisions[1].x05 === "Confirmed visually" &&
            detail.textContent.includes("QA-CORRECTED"), "correction is reflected in the open modal");
          detail.querySelector("[data-dialog-close]").click();
          await new Promise(resolve => detail.addEventListener("close", resolve, {once: true}));
          check(refreshes === 4 && values.P1_SEARCH === "Billing" && values.P1_STATUS === "DONE", "completion refreshes the existing filters");
          clear.click();
          check(refreshes === 5 && values.P1_SEARCH === "" && search.value === "" && values.P1_STATUS === "DONE" &&
            !report.querySelector("mark") && clear.hidden && document.activeElement === search,
            "clearing search removes highlights, preserves status and returns focus");
          const removal = document.querySelector("#inv-delete-execution");
          const deleteButton = report.querySelector("[data-delete-execution]");
          deleteButton.click();
          check(removal.open && removal.querySelector("[data-delete-name]").textContent === "demo.pdf" &&
            removal.querySelector("[data-confirm-delete]").textContent === "Delete", "confirm the selected file with Delete");
          removal.querySelector("[data-cancel-delete]").click();
          check(!removal.open && !removals.length, "cancel does not remove the execution");
          deleteButton.click();
          removal.querySelector("[data-confirm-delete]").click();
          await Promise.resolve();
          check(!removal.open && refreshes === 6 && removals.length === 1 && removals[0][0] === "HIDE_EXECUTION" &&
            removals[0][1].x01 === "Direct" && removals[0][1].x02 === "abcdef", "refresh after confirming explicit removal");
          document.body.dataset.outcome = "pass";
        } catch (e) {
          document.body.dataset.outcome = e.message;
        } })();
        """
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "history.html"
            path.write_text("<!doctype html><meta charset=utf-8><style>" + css + "</style><body>" +
                            global_markup() + fixture + "<script>" + setup + script + checks + "</script>", encoding="utf8")
            result = subprocess.run([BROWSER, "--headless", "--disable-gpu", "--disable-background-networking",
                                     "--no-first-run", "--force-prefers-reduced-motion", "--window-size=1100,700", "--virtual-time-budget=1500",
                                     "--user-data-dir=" + str(Path(temp) / "profile"), "--dump-dom", path.as_uri()],
                                    capture_output=True, timeout=45, check=True)
            outcome = re.search(rb'<body data-outcome="([^"]+)"', result.stdout)
            self.assertEqual(outcome[1] if outcome else None, b"pass")


@unittest.skipUnless(BROWSER, "A local Chromium browser is required for the APEX controls test")
class ApexControlsTest(unittest.TestCase):
    def test_query_settings_save_only_after_confirmation(self):
        source = (APP / "pages/p00012-query-settings.apx").read_text(encoding="utf8")
        script = re.search(r"```javascript\n(.*?)\n\s*```", source, re.S)[1]
        setup = """
        const model="xai.grok-4.7", alternate="xai.grok-4.3", models=[model,alternate];
        const stored="## Saved instructions\\n\\nAn instruction.";
        const markdown="## Rules\\n\\n- Use the **registered status**.";
        let saves=[], previews=[], successes=0;
        window.apex={server:{process:async (name,args)=>{
          if(name==="READ_QUERY_SETTINGS") return {model,models,enabled:"N",instructions:stored.replaceAll("\\n","\\r\\n"),ready:1,maxQuestionChars:500};
          if(name==="PREVIEW_QUERY_MARKDOWN") {
            previews.push(args.x01);
            if(args.x01===stored) return {html:"<h2>Saved instructions</h2>"+"<p>An instruction.</p>".repeat(60)};
            return {html:'<h2 id="unexpected">Rules</h2><ul><li>Use the <strong>registered status</strong>.</li></ul><p><a href="https://example.invalid">Link</a><img src="https://example.invalid/image.png"></p>'};
          }
          saves.push(args);
          return {saved:true,settings:{model:args.x05,models,enabled:args.x01,instructions:args.x02,ready:1,maxQuestionChars:Number(args.x04)}};
        }},message:{showPageSuccess:()=>successes++}};
        """
        checks = """
        setTimeout(async ()=>{
          try {
            const check=(condition,message)=>{if(!condition) throw Error(message);};
            const enabled=document.querySelector("#inv-query-enabled");
            const instructions=document.querySelector("#inv-query-instructions");
            const save=document.querySelector(".inv-query-save");
            const dialog=document.querySelector("dialog[data-review]");
            check(save.disabled && !enabled.disabled && !enabled.checked,"clean settings do not submit");
            const modelSelect=document.querySelector(".inv-inset-label > select#inv-query-model");
            const maximum=document.querySelector("#inv-query-maximum");
            check(modelSelect && !modelSelect.disabled && modelSelect.options.length===2 && modelSelect.options[1].value===alternate &&
                  modelSelect.value===model && modelSelect.labels[0].querySelector("span").textContent==="Model",
                  "the default model is selected and the alternate model is offered");
            modelSelect.value=alternate;
            modelSelect.dispatchEvent(new Event("change",{bubbles:true}));
            check(!save.disabled,"changing just the model enables Save");
            save.click();
            dialog.querySelector("[data-cancel]").click();
            check(!saves.length,"cancelling a model change leaves the saved settings intact");
            modelSelect.value=model;
            modelSelect.dispatchEvent(new Event("change",{bubbles:true}));
            check(save.disabled,"selecting the saved model returns the form to a clean state");
            const enabledBox=enabled.getBoundingClientRect();
            const labelBox=enabled.labels[0].querySelector("span").getBoundingClientRect();
            check(enabled.labels[0].textContent.trim()==="Enable AI Assistant" && enabledBox.right<labelBox.left &&
                  Math.abs((enabledBox.top+enabledBox.bottom)-(labelBox.top+labelBox.bottom))<2 &&
                  modelSelect.getBoundingClientRect().top>labelBox.bottom,"the toggle sits beside its label above the model");
            check(!document.querySelector("#inv-query-profile") && !document.querySelector("#inv-query-status").textContent,
                  "a ready profile does not add a status message");
            check(maximum.valueAsNumber===500 &&
                  maximum.labels[0].getBoundingClientRect().left>=modelSelect.labels[0].getBoundingClientRect().right,
                  "the default maximum is shown to the right of the model");
            maximum.value="1001";
            maximum.dispatchEvent(new Event("input",{bubbles:true}));
            check(save.disabled && document.querySelector("#inv-query-status").textContent.includes("1 to 1000"),
                  "an invalid maximum keeps settings from being saved");
            maximum.value="750";
            maximum.dispatchEvent(new Event("input",{bubbles:true}));
            check(!save.disabled,"changing just the maximum enables Save");
            const panel=document.querySelector(".inv-query-settings");
            const rootFont=parseFloat(getComputedStyle(document.documentElement).fontSize);
            const preview=document.querySelector("#inv-query-preview");
            const previewButton=document.querySelector("#inv-query-preview-button");
            const editButton=document.querySelector("#inv-query-edit-button");
            const previewBox=preview.getBoundingClientRect();
            check(Math.abs(maximum.labels[0].getBoundingClientRect().right-previewBox.right)<=1,
                  "the settings row spans the same width as the instructions editor");
            const [helpId,countId]=instructions.getAttribute("aria-describedby").split(" ");
            const help=document.getElementById(helpId);
            const count=document.getElementById(countId);
            check(count.textContent===stored.length+" / 2000","saved Markdown is counted in the preview");
            check(help?.tagName==="P" && help.getBoundingClientRect().bottom<=enabledBox.top,
                  "the Markdown help is a paragraph above the enable control");
            check(Math.abs(previewBox.height-invoiceScrollSpace(panel, preview.parentElement))<=1,
                  "the Markdown frame fills the available height");
            check(previews[0]===stored && !preview.hidden && preview.querySelector("h2")?.textContent==="Saved instructions" &&
                  instructions.hidden && previewButton.hidden && !editButton.hidden,"saved Markdown opens in preview");
            check(preview.scrollHeight>preview.clientHeight && getComputedStyle(preview).overflowY==="auto" &&
                  preview.classList.contains("inv-scroll-frame") && instructions.classList.contains("inv-scroll-frame"),
                  "both modes use the shared scrollbar and long preview content scrolls inside its frame");
            const editButtonBox=editButton.getBoundingClientRect();
            check(editButton.querySelector("svg") && editButtonBox.width===editButtonBox.height &&
                  editButtonBox.right<=previewBox.right && editButtonBox.top<previewBox.top+rootFont,
                  "the edit icon is square and appears at the top right of the preview");
            preview.click();
            check(preview.hidden && !instructions.hidden && !previewButton.hidden && document.activeElement===instructions &&
                  instructions.value===stored,"clicking the preview opens and focuses the source editor");
            const editBox=instructions.getBoundingClientRect();
            check(instructions.rows===12 && editBox.height>=15*rootFont && editBox.width>36*rootFont &&
                  editBox.height===previewBox.height,"preview and editor share the same height");
            panel.style.inlineSize="320px";
            check(instructions.clientWidth<=panel.clientWidth,"the editor fits a narrow settings panel");
            panel.style.inlineSize="";
            instructions.value="😀".repeat(2000);
            instructions.dispatchEvent(new Event("input",{bubbles:true}));
            check(!save.disabled && count.textContent==="2000 / 2000","supplementary characters count once");
            instructions.value+="😀";
            instructions.dispatchEvent(new Event("input",{bubbles:true}));
            check(save.disabled && previewButton.disabled && count.textContent==="2001 / 2000",
                  "oversized Unicode instructions cannot be saved or previewed");
            instructions.value="";
            instructions.dispatchEvent(new Event("input",{bubbles:true}));
            previewButton.click();
            check(count.textContent==="0 / 2000","clearing the draft refreshes the counter");
            check(!preview.hidden && preview.textContent==="No query instructions yet." && previews.length===1,
                  "empty instructions show an editable preview without requesting Markdown conversion");
            editButton.click();
            check(!instructions.hidden && document.activeElement===instructions,"the edit button focuses the source editor");
            enabled.click();
            modelSelect.value=alternate;
            modelSelect.dispatchEvent(new Event("change",{bubbles:true}));
            instructions.value=markdown;
            instructions.dispatchEvent(new Event("input",{bubbles:true}));
            const escapeEdit=new KeyboardEvent("keydown", {key:"Escape", bubbles:true, cancelable:true});
            instructions.dispatchEvent(escapeEdit);
            await new Promise(resolve=>setTimeout(resolve,0));
            check(escapeEdit.defaultPrevented && previews[1]===markdown && !preview.hidden && preview.querySelector("h2")?.textContent==="Rules" &&
                  preview.querySelector("ul strong")?.textContent==="registered status" && !preview.querySelector("a, img, [id]") &&
                  instructions.value===markdown && !saves.length,"Escape shows the draft without active elements or saving");
            check(instructions.hidden && document.activeElement===preview,"returning to preview focuses the scrollable region");
            editButton.click();
            save.click();
            check(dialog.open && dialog.textContent.includes("xAI") && dialog.textContent.includes(alternate) && !saves.length,
                  "confirmation names the selected model and discloses the destination");
            dialog.querySelector("[data-cancel]").click();
            save.click();
            dialog.querySelector("[data-confirm]").click();
            await new Promise(resolve=>setTimeout(resolve,0));
            check(saves.length===1 && saves[0].x01==="Y" && saves[0].x02===markdown && saves[0].x03==="Y" && saves[0].x04==="750" && saves[0].x05===alternate,
                  "the original Markdown is submitted with explicit consent");
            check(save.disabled && enabled.checked && modelSelect.value===alternate && maximum.valueAsNumber===750 &&
                  instructions.value===markdown && successes===1 &&
                  instructions.hidden && !preview.hidden,"saved Markdown returns to preview");
            document.body.dataset.outcome="pass";
          } catch(e) { document.body.dataset.outcome=e.message; }
        }, 40);
        """
        css = re.search(r"```css\n(.*?)\n\s*```", source, re.S)[1]
        self.run_controls(("00012",), setup + script + checks, f'<style>{css}</style><button class="inv-query-save">Save</button>')

    def test_query_agent_renders_literal_results_and_manages_conversations(self):
        setup = """
        const literal="<img src=x>";
        const sql="select bucket from inv_ai_monitoring where source = :source /* <img src=x> */";
        const exact="12345678901234567890.123456";
        let asked, createdName, deletes=0;
        const threads={first:[{
            question:"Prior question",
            result:{status:"ok",sql,turnId:"TURN",presentation:"pie",filters:{metric:"executions",dimension:"state"},
                    rows:[{group:"DONE",value:8},{group:"ERROR",value:2}]}
          }]};
        window.apex={server:{process:async (name,args)=>{
          if(name==="MANAGE_INV_CONVERSATIONS" && args.x01==="create") {
            createdName=args.x02;
            threads.second=[];
            return {conversationId:"second"};
          }
          if(name==="MANAGE_INV_CONVERSATIONS" && args.x02==="second") {
            if(++deletes===1) return {deleted:false};
            delete threads.second;
            return {deleted:true};
          }
          if(name==="RESTORE_QUERY_CONVERSATION") {
            const id=args.x01 || "first";
            return {conversationId:id,conversations:Object.keys(threads).map(id=>({id,title:id==="second"?createdName:id})),turns:threads[id]};
          }
          asked=args;
          const result={status:"ok",conversationId:args.x02,filters:{metric:"amounts",dimension:"none",source:"Batch",field:"invoice_total"},
                  rows:Array.from({length:51},()=>({group:literal,value:exact}))};
          threads[args.x02].push({question:args.x01,result});
          return result;
        }}};
        """
        checks = """
        setTimeout(async()=>{
          try {
            const check=(condition,message)=>{if(!condition) throw Error(message);};
            const tick=()=>new Promise(resolve=>setTimeout(resolve,0));
            const dialog=document.querySelector("#inv-query-dialog");
            document.querySelector(".inv-query-launcher").click();
            await tick();
            const question=dialog.querySelector("textarea");
            const history=dialog.querySelector(".inv-query-history");
            const status=dialog.querySelector("[role=status]");
            const view=history.querySelector(".inv-query-view");
            const chart=history.querySelector(".inv-query-chart");
            check(!asked && history.querySelector(".inv-query-question").textContent==="Prior question" &&
                  view.value==="pie" && chart.querySelector(".inv-query-pie") &&
                  Number.parseFloat(getComputedStyle(view).borderRadius)>0,
                  "opening a different page restores the session conversation and its requested pie chart");
            const pie=chart.querySelector(".inv-query-pie");
            const colors=[...pie.querySelectorAll("path")].map(sector=>getComputedStyle(sector).fill);
            const keys=[...chart.querySelectorAll(".inv-query-key")].map(key=>getComputedStyle(key).backgroundColor);
            check(pie.getBoundingClientRect().width>=160 && new Set(colors).size===2 && colors.every((color,i)=>color===keys[i]),
                  "the larger pie uses distinct colors that match its legend");
            const heading=history.querySelector(".inv-query-result-heading");
            const add=heading.querySelector('[aria-label="Add visualization"]');
            const sqlButton=add.previousElementSibling;
            check(add.querySelector("svg") && sqlButton.textContent==="SQL" && sqlButton.previousElementSibling===view &&
                  view.getBoundingClientRect().right<sqlButton.getBoundingClientRect().left &&
                  sqlButton.getBoundingClientRect().right<add.getBoundingClientRect().left &&
                  heading.getBoundingClientRect().top<chart.getBoundingClientRect().top,
                  "place the result selector, SQL and Add visualization together in the result header");
            heading.style.inlineSize="14rem";
            const description=heading.querySelector("p");
            const descriptionBounds=description.getBoundingClientRect();
            const actionsBounds=add.parentElement.getBoundingClientRect();
            check(description.scrollWidth>description.clientWidth && getComputedStyle(description).textOverflow==="ellipsis" &&
                  description.title===description.textContent && descriptionBounds.right<actionsBounds.left &&
                  Math.abs(descriptionBounds.top+descriptionBounds.height/2-actionsBounds.top-actionsBounds.height/2)<1,
                  "a compact answer truncates its title and keeps the controls on the same line");
            heading.style.inlineSize="";
            const output=chart.parentElement;
            const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
            view.focus();
            view.value="bar";
            view.dispatchEvent(new Event("change"));
            const bars=[...chart.querySelectorAll(".inv-query-bar span")];
            check(bars.length===2 && chart.textContent.includes("Complete") && bars[1].style.inlineSize==="25%" &&
                  bars[0].getBoundingClientRect().height>=10 &&
                  bars.every((bar,i)=>getComputedStyle(bar).backgroundColor===colors[i]),
                  "the same counts use thicker proportional bars with matching category colors");
            const [resize]=output.getAnimations();
            check(reduced ? !resize : resize?.effect.getTiming().duration===300 &&
                  resize.effect.getKeyframes()[0].height!==resize.effect.getKeyframes()[1].height,
                  "changing the result animates its height unless motion is reduced");
            view.value="table";
            view.dispatchEvent(new Event("change"));
            check(chart.hidden && !history.querySelector(".inv-query-results").hidden && document.activeElement===view &&
                  (reduced ? !output.getAnimations().length : resize.playState==="idle" && output.getAnimations().length===1),
                  "a rapid switch replaces the animation, keeps focus and shows the table");
            output.getAnimations().forEach(animation=>animation.finish());
            sqlButton.click();
            const sqlDialog=document.querySelector("#inv-query-sql-dialog");
            check(sqlDialog.open && sqlDialog.querySelector("code").textContent===sql && !sqlDialog.querySelector("img") &&
                  !sqlDialog.querySelector("table") && !sqlDialog.querySelector("[data-aux-close]").textContent.trim(),
                  "the SQL-only dialog shows literal SQL and an icon close control");
            sqlDialog.querySelector("[data-aux-close]").click();
            sqlDialog.getAnimations().forEach(animation=>animation.finish());
            await tick();
            question.value="  "+literal+"  ";
            question.dispatchEvent(new Event("input"));
            document.querySelector("[data-query-send]").click();
            await tick();
            const latest=history.lastElementChild;
            check(asked.x01===literal && asked.x02==="first" && latest.querySelector(".inv-query-question").textContent===literal &&
                  latest.querySelector("td").textContent===literal && !latest.querySelector("img"),
                  "user text and results stay literal");
            check(latest.querySelectorAll("tbody tr").length===50 && latest.textContent.includes(exact) &&
                  !latest.querySelector(".inv-query-chart"),
                  "limit the currency groups and preserve exact decimal amounts in the table");
            const menu=dialog.querySelector(".inv-query-menu");
            menu.querySelector("summary").click();
            menu.querySelector("[data-query-create]").click();
            const newDialog=document.querySelector("#inv-query-create-dialog");
            const nameInput=newDialog.querySelector("[data-query-name]");
            const save=newDialog.querySelector("[data-query-confirm-create]");
            check(newDialog.open && nameInput.maxLength===20 && save.disabled && !createdName,
                  "new conversations prompt for a name capped at twenty characters");
            nameInput.value="a".repeat(21);
            nameInput.dispatchEvent(new Event("input"));
            check(save.disabled,"an oversized conversation name cannot be submitted");
            nameInput.value="New status check";
            nameInput.dispatchEvent(new Event("input"));
            save.click();
            await tick();
            const second=dialog.querySelector('[data-conversation-id="second"]');
            check(!newDialog.open && !history.children.length && createdName==="New status check" &&
                  second.textContent===createdName && second.getAttribute("aria-current")==="true" && !status.textContent,
                  "creating opens an empty conversation without deleting the earlier thread");
            menu.querySelector("summary").click();
            menu.querySelector("[data-query-delete]").click();
            const deletion=document.querySelector("#inv-query-delete-dialog");
            const confirm=deletion.querySelector("[data-query-confirm-delete]");
            check(deletion.open && !deletes,"deletion requests confirmation");
            confirm.click();
            await tick();
            check(deletion.open && second.isConnected && deletion.querySelector("[role=status]").textContent.includes("could not be updated"),
                  "a failed deletion keeps the conversation available");
            confirm.click();
            await tick();
            check(!deletion.open && !second.isConnected && history.children.length===2 && !status.textContent &&
                  document.activeElement===question,"delete only the chosen conversation and restore the remaining thread");
            document.body.dataset.outcome="pass";
          } catch(e) { document.body.dataset.outcome=e.message; }
        }, 40);
        """
        for reduced_motion in (False, True):
            with self.subTest(reduced_motion=reduced_motion):
                self.run_controls(("00010",), setup + checks, query_launcher_markup(), reduced_motion=reduced_motion)

    def test_dashboard_pins_refreshes_and_rearranges_saved_visualizations(self):
        script = """
        const pageUrl=new URL(location.href);
        pageUrl.searchParams.set("session","123");
        window.history.replaceState(null,"",pageUrl.href);
        const base=document.createElement("base");
        base.href=new URL(".",pageUrl.href).href;
        document.head.append(base);
        const globalScrollStyles=[...document.querySelectorAll("style")].find(style=>style.textContent.includes(".inv-scroll-frame {"));
        document.body.append(globalScrollStyles);
        const sharedChatStyles=[...document.querySelectorAll("style")].find(style=>style.textContent.includes(".inv-query-chat, .inv-dashboard-page"));
        document.body.append(sharedChatStyles);
        const resizeObservers=new Map();
        window.ResizeObserver=class extends ResizeObserver {
          constructor(callback) { super(callback); this.notify=callback; }
          observe(element, options) { super.observe(element,options); resizeObservers.set(element,this.notify); }
        };
        const result={status:"ok",sql:"select count(*) from inv_ai_monitoring",presentation:"bar",
          filters:{metric:"executions",dimension:"state"},rows:[{group:"DONE",value:8},{group:"ERROR",value:2}]};
        const total={id:8,title:"Completed executions",presentation:"total",result:{...result,
          filters:{metric:"executions",dimension:"none",state:"DONE"},rows:[{group:"Total",value:8}]}};
        const legacy={id:9,title:"Older visualization",presentation:"pie"};
        const savedAt="2026-11-24T08:30:00Z";
        const refreshes=[], saves=[], deletes=[];
        let saved, finishRefresh, finishBoardRead, delayedBoardRead, reads=0, snapshotValue=8, refreshedLegacy=false;
        let qualityName, seeded=false, failSave=false, failDelete=false, operationsExists=true;
        let order=[7,8,9], pendingPins=[];
        document.querySelector("#inv-dashboard-test-region").append(document.querySelector("[data-dashboard-page]"));
        window.apex={server:{process:async(name,data)=>{
          if(name==="RESTORE_QUERY_CONVERSATION") return {conversationId:"fixture-session",
            conversations:[{id:"fixture-session",title:"Counts by status"}],
            turns:[{question:"Counts by status",result:{...result,turnId:"TURN"}}]};
          if(name!=="MANAGE_INV_DASHBOARDS") throw Error(name);
          if(data.x01==="list") return {dashboards:[
            ...(operationsExists ? [{id:1,name:"Operations"}] : []),
            ...(qualityName ? [{id:2,name:qualityName}] : [])
          ]};
          if(data.x01==="create" && data.x02==="Quality") {
            qualityName=data.x02;
            return {id:2};
          }
          if(data.x01==="create" && data.x02.toLowerCase()==="operations") return {error:"A dashboard with this name already exists."};
          if(data.x01==="read") {
            reads++;
            if(data.x02===delayedBoardRead) await new Promise(resolve=>{finishBoardRead=resolve;});
            const tiles=seeded && data.x02==="2" ? [
              saved && {...saved,refreshedAt:savedAt,result:{...result,rows:[{group:"DONE",value:snapshotValue},{group:"ERROR",value:2},{group:"RUNNING",value:0}]}},
              total, {...legacy,result:refreshedLegacy?result:null}
            ].filter(Boolean) : [];
            return {id:data.x02,name:qualityName,tiles:order.map(id=>tiles.find(tile=>tile.id===id)).filter(Boolean),
              pendingPins:data.x02==="2" ? pendingPins : []};
          }
          if(data.x01==="refresh" && data.x02==="2") {
            refreshes.push(data.x03);
            return new Promise(resolve=>{finishRefresh=()=>{
              if(data.x03===7) snapshotValue=12;
              if(data.x03===9) refreshedLegacy=true;
              resolve(data.x03===8 ? {error:"Fixture failure"} : {refreshed:true});
            };});
          }
          if(data.x01==="save" && data.x02==="2") {
            const operations=data.f01.map(JSON.parse);
            saves.push(operations);
            if(failSave) return {error:"Fixture save failed"};
            for(const operation of operations) {
              if(operation.action==="pin") {
                seeded=true;
                saved={id:7,title:operation.title,presentation:operation.presentation};
              } else if(operation.action==="layout" && operation.tileId===7) {
                saved={...saved,columnSpan:operation.columnSpan,rowSpan:operation.rowSpan};
                order=[8,9,7];
              } else if(operation.action==="remove" && operation.tileId===8) {
                order=order.filter(id=>id!==8);
              } else if(operation.action==="rename_tile" && operation.tileId===7) {
                saved={...saved,title:operation.title};
              } else throw Error("Unexpected dashboard edit");
            }
            return {saved:true};
          }
          if(data.x01==="rename" && data.x02==="2") {
            if(data.x03.toLowerCase()==="operations") return {error:"A dashboard with this name already exists."};
            qualityName=data.x03;
            return {renamed:true};
          }
          if(data.x01==="delete") {
            deletes.push(data.x02);
            if(failDelete) return {error:"Fixture delete failed"};
            if(data.x02==="2") qualityName=undefined;
            else if(data.x02==="1") operationsExists=false;
            else throw Error("Unexpected dashboard deletion");
            return {deleted:true};
          }
          throw Error("Unexpected dashboard request");
        }}};
        const action=(tile,name)=>{
          const menu=tile.querySelector("[data-board-tile-menu]");
          menu.click();
          [...menu.parentElement.querySelectorAll("button")].find(button=>button.textContent===name).click();
        };
        setTimeout(async()=>{
          try {
            const check=(condition,message)=>{if(!condition) throw Error(message);};
            const tick=()=>new Promise(resolve=>setTimeout(resolve,0));
            const panel=document.querySelector("#inv-query-dialog");
            const tabs=document.querySelector("[data-board-tabs]");
            const tabNav=tabs.parentElement;
            const selected=()=>tabs.querySelector('[aria-selected="true"]');
            const dashboardPanel=document.querySelector("#inv-dashboard-panel");
            const finishMotion=()=>panel.getAnimations().forEach(animation=>animation.finish());
            const refresh=document.querySelector("[data-board-refresh]");
            const newBoard=document.querySelector("[data-board-create]");
            const saveBoard=document.querySelector("[data-board-save]");
            const title=document.querySelector(".t-Region-header h1 button");
            check(selected().dataset.boardId==="1" && reads===1 && refresh.disabled && saveBoard.disabled &&
                  title.textContent.trim()==="Operations" && dashboardPanel.getAttribute("aria-labelledby")===selected().id,
                  "the dashboard opens with a cached read and disables refresh when empty");
            check(refresh.closest(".t-Region-headerItems--buttons") && newBoard.closest(".t-Region-headerItems--buttons") &&
                  saveBoard.parentElement.lastElementChild===saveBoard && tabs.classList.contains("inv-dashboard-tabs") &&
                  tabNav.getBoundingClientRect().width===tabNav.parentElement.getBoundingClientRect().width &&
                  getComputedStyle(dashboardPanel).overflowX==="hidden" && getComputedStyle(dashboardPanel).overflowY==="auto" &&
                  [refresh,newBoard].every(button=>button.querySelector('svg[aria-hidden="true"]') && !button.textContent.trim() && button.getAttribute("aria-label")),
                  "actions are in the region header and tabs span the dashboard width");
            const footerGap=document.querySelector("#t_Footer").getBoundingClientRect().top-tabNav.getBoundingClientRect().bottom;
            check(footerGap<=0 && footerGap>=-1,`tab strip meets the footer (${footerGap}px gap)`);
            const activeTabStyle=getComputedStyle(selected());
            check(activeTabStyle.backgroundColor==="rgb(199, 70, 52)" && activeTabStyle.borderRadius==="0px" &&
                  activeTabStyle.fontWeight===getComputedStyle(tabs).fontWeight &&
                  Math.abs(selected().getBoundingClientRect().top-tabNav.getBoundingClientRect().top-
                    parseFloat(getComputedStyle(tabNav).borderTopWidth))<1,
                  "the active tab uses the header red, square corners, regular text and no gap below the gray line");
            newBoard.click();
            const duplicate=document.querySelector("#inv-query-save-dialog");
            const dashboardName=duplicate.querySelector("[data-dashboard-name]");
            dashboardName.focus();
            const nameFocus=getComputedStyle(dashboardName.parentElement);
            const createSubmit=duplicate.querySelector("[data-dashboard-submit]");
            check(getComputedStyle(dashboardName.previousElementSibling).textDecorationLine==="none" &&
                  nameFocus.outlineStyle==="none" && nameFocus.borderColor==="rgb(138, 117, 100)" &&
                  Math.abs(createSubmit.getBoundingClientRect().right-createSubmit.parentElement.getBoundingClientRect().right)<1,
                  "the dashboard name shows focus on its border and Save sits at the right of the dialog");
            const createClose=duplicate.querySelector("[data-aux-close]");
            const closeBounds=createClose.getBoundingClientRect();
            check(createClose.classList.contains("inv-query-header-button") && createClose.querySelector(".fa-times") &&
                  closeBounds.width===closeBounds.height,"the dashboard dialog uses the assistant's square close button");
            dashboardName.value=" operations ";
            duplicate.querySelector("[data-dashboard-submit]").click();
            await tick();
            check(duplicate.open && duplicate.textContent.includes("already exists"),"duplicate create displays the existing-name error in place");
            duplicate.querySelector("[data-aux-close]").click();
            document.querySelector(".inv-query-launcher").click();
            finishMotion();
            await tick();
            const view=panel.querySelector(".inv-query-view");
            view.value="pie";
            view.dispatchEvent(new Event("change"));
            const add=panel.querySelector('.inv-query-result-heading [aria-label="Add visualization"]');
            check(add.querySelector("svg") && !add.textContent.trim(),"the chat answer exposes an icon-only action in its header");
            add.click();
            await tick();
            const save=document.querySelector("#inv-query-save-dialog");
            check(save.open && save.querySelectorAll("option").length===2,"save dialog offers an existing board or a new board");
            const target=save.querySelector("[data-dashboard-target]");
            target.focus();
            check(getComputedStyle(target.previousElementSibling).textDecorationLine==="none" &&
                  getComputedStyle(target.parentElement).outlineStyle==="solid",
                  "the Dashboard field uses an accessible outline without underlining the label");
            save.querySelector("[data-dashboard-title]").value="By status";
            save.querySelector("[data-dashboard-name]").value="Quality";
            save.querySelector("[data-dashboard-submit]").click();
            await tick();
            finishMotion();
            await tick();
            check(!save.open && !panel.open && !saveBoard.disabled && refresh.disabled && !saves.length &&
                  dashboardPanel.textContent.includes("By status"),"pin previews the chosen view as a draft without saving it");
            saveBoard.click();
            await tick();
            const [pinned]=saves[0];
            check(saveBoard.disabled && !refresh.disabled && pinned.turnId==="TURN" && pinned.presentation==="pie" &&
                  pinned.clientId.startsWith("draft-") && !Object.values(pinned).includes(result.sql),
                  "Save submits the selected view and trusted turn identifier without raw SQL");
            let tile=document.querySelector(".inv-dashboard-tile");
            check(selected().dataset.boardId==="2" && location.hash==="#dashboard-2" &&
                  tile.querySelector("h3").textContent.trim()==="By status" && tile.querySelector(".inv-query-view").value==="pie" &&
                  !tile.querySelector(":scope > p") &&
                  tile.querySelector(".inv-query-pie").getBoundingClientRect().width>160 &&
                  tile.querySelector("time").dateTime===savedAt &&
                  document.querySelector(".inv-dashboard-total strong").textContent==="8",
                  "select the new board and give the pie and total their own large display areas");
            selected().dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowLeft",bubbles:true}));
            const operations=tabs.firstElementChild;
            check(document.activeElement===operations && selected().dataset.boardId==="2",
                  "arrow keys move focus before manual tab activation");
            operations.click();
            await tick();
            check(selected()===operations && location.hash==="#dashboard-1" &&
                  location.pathname===pageUrl.pathname && location.search===pageUrl.search,
                  "tab activation retains the APEX route and session despite the base element");
            pageUrl.hash="dashboard-2";
            const tabsTop=tabNav.getBoundingClientRect().top;
            const panelHeight=dashboardPanel.clientHeight;
            delayedBoardRead="2";
            window.history.pushState(null,"",pageUrl.href);
            window.dispatchEvent(new HashChangeEvent("hashchange"));
            const skeleton=dashboardPanel.querySelector(".inv-dashboard-skeleton");
            check(dashboardPanel.getAttribute("aria-busy")==="true" && getComputedStyle(skeleton).visibility==="hidden",
                  "the panel marks loading without flashing a placeholder immediately");
            await new Promise(resolve=>setTimeout(resolve,150));
            check(getComputedStyle(skeleton).visibility==="visible" && skeleton.getAttribute("aria-hidden")==="true" &&
                  dashboardPanel.clientHeight===panelHeight && tabNav.getBoundingClientRect().top===tabsTop,
                  "a slow switch shows a decorative skeleton and keeps the tab bar fixed");
            delayedBoardRead=null;
            finishBoardRead();
            await tick();
            check(selected().dataset.boardId==="2" && refreshes.length===0 && !refresh.disabled &&
                  dashboardPanel.textContent.includes("No saved result") && dashboardPanel.getAttribute("aria-busy")==="false" &&
                  !dashboardPanel.hasAttribute("data-show-skeleton") && tabNav.getBoundingClientRect().top===tabsTop,
                  "switching tabs reads saved results and guides older tiles to manual refresh");
            const tabGrid=dashboardPanel.querySelector("[data-board-tiles]");
            const tabMotion=tabGrid.getAnimations();
            check(matchMedia("(prefers-reduced-motion: reduce)").matches ? !tabMotion.length :
                  tabMotion.length===1 && tabMotion[0].effect.getKeyframes()[0].opacity<1 &&
                  tabMotion[0].effect.getKeyframes()[0].translate===undefined,
                  "switching boards reveals only the selected dashboard and respects the motion preference");
            tabMotion.forEach(animation=>animation.finish());
            const previousReads=reads;
            const confirmRefresh=document.querySelector("[data-board-refresh-confirm]");
            const progress=document.querySelector("[data-board-refresh-progress]");
            const actionsAlignRight=dialog=>{
              const actions=dialog.querySelector(".inv-query-result-actions");
              const [cancel,primary]=Array.from(actions.querySelectorAll("button")).slice(-2);
              const cancelBounds=cancel.getBoundingClientRect();
              const primaryBounds=primary.getBoundingClientRect();
              return cancelBounds.right<primaryBounds.left &&
                Math.abs(primaryBounds.right-actions.getBoundingClientRect().right)<1;
            };
            refresh.click();
            check(confirmRefresh.open && refreshes.length===0,"the refresh icon asks for confirmation before running any queries");
            check(actionsAlignRight(confirmRefresh),"Cancel and Refresh are aligned to the right");
            confirmRefresh.querySelector("[data-board-refresh-cancel]").click();
            check(!confirmRefresh.open && !progress.open && reads===previousReads,"cancel leaves cached results untouched");
            const realNow=performance.now;
            let refreshClock=0;
            performance.now=()=>refreshClock;
            refresh.click();
            confirmRefresh.querySelector("[data-board-refresh-start]").click();
            const bar=progress.querySelector("progress");
            const percent=progress.querySelector("[data-board-refresh-percent]");
            const progressClose=progress.querySelector("header [data-board-progress-close]");
            const finishedTag=progress.querySelector("[data-board-refresh-finished]");
            const statusRow=progress.querySelector("[data-board-refresh-status]");
            const resultHeaders=[...progress.querySelectorAll("thead th")];
            const firstResult=progress.querySelector("tbody tr");
            const rowPadding=getComputedStyle(firstResult.cells[0]);
            const rem=Number.parseFloat(getComputedStyle(document.documentElement).fontSize);
            check(progress.open && bar.max===3 && bar.value===0 && refreshes.join() === "7" &&
                  progress.textContent.includes("1 of 3 · By status") && percent.textContent==="0%" &&
                  percent.getBoundingClientRect().left>statusRow.getBoundingClientRect().left &&
                  bar.getBoundingClientRect().top-statusRow.getBoundingClientRect().bottom<rem &&
                  progress.getBoundingClientRect().width>30*rem && Number.parseFloat(rowPadding.paddingInlineStart)>0 &&
                  Number.parseFloat(rowPadding.paddingInlineEnd)>0 && progressClose.querySelector(".fa-times") && finishedTag.hidden,
                  "the progress dialog is wider, with padded rows, a right-aligned percentage and a close icon in its header");
            check(resultHeaders.map(cell=>cell.textContent).join() === "Visualization,Status,Time" &&
                  resultHeaders.every(cell=>cell.scope==="col" && getComputedStyle(cell).position==="sticky") &&
                  firstResult.cells[0].scope==="row" && firstResult.cells[2].textContent==="—" &&
                  [...firstResult.cells].every(cell=>getComputedStyle(cell).verticalAlign==="middle"),
                  "refresh results have three sticky column headers and vertically centered cells");
            const dismiss=new Event("cancel",{cancelable:true});
            progress.dispatchEvent(dismiss);
            check(dismiss.defaultPrevented && progress.querySelector("[data-board-progress-close]").disabled,"dismissal waits for the refresh to finish");
            refreshClock+=3723000;
            finishRefresh();
            await tick();
            check(bar.value===1 && percent.textContent==="33%" && refreshes.join() === "7,8" && progress.textContent.includes("2 of 3 · Completed executions"),
                  "queries run in sequence and progress advances after each response");
            refreshClock+=4500;
            finishRefresh();
            await tick();
            check(bar.value===2 && refreshes.join() === "7,8,9" && progress.textContent.includes("Failed"),
                  "a failed query is marked and later visualizations still update");
            refreshClock+=1000;
            finishRefresh();
            await tick();
            performance.now=realNow;
            check(bar.value===3 && percent.textContent==="100%" && progress.textContent.includes("2 of 3 visualizations updated. 1 failed.") &&
                  document.querySelector(".inv-dashboard-total strong").textContent==="8" && !dashboardPanel.textContent.includes("No saved result"),
                  "the summary reports partial success and the failed visualization keeps its last saved result");
            const durations=[...progress.querySelectorAll("tbody time")];
            check(!finishedTag.hidden && finishedTag.textContent==="Finished" &&
                  finishedTag.getBoundingClientRect().left>progress.querySelector("header h2").getBoundingClientRect().right &&
                  finishedTag.getBoundingClientRect().right<progressClose.getBoundingClientRect().left &&
                  durations.map(time=>time.textContent).join(",")==="01:02:03,00:00:05,00:00:01" &&
                  durations.every(time=>time.parentElement.cellIndex===2),
                  "Finished is shown next to Close and durations appear in the Time column");
            progress.querySelector("[data-board-progress-close]").click();
            await tick();
            check(!progress.open && document.activeElement===refresh,"closing the completed refresh restores focus");
            tile=document.querySelector(".inv-dashboard-tile");
            const tileView=tile.querySelector(".inv-query-view");
            const cardControls=tile.querySelector("header .inv-dashboard-card-controls");
            check(tileView.parentElement===cardControls &&
                  tileView.parentElement.firstElementChild===tileView,"put the dashboard view selector before the card actions in its header");
            const hidesIdleControls=matchMedia("(hover: hover) and (pointer: fine)").matches && !tile.matches(":hover");
            const tileHeading=tile.querySelector("header h3 button > span");
            const originalTitle=tileHeading.textContent;
            tileHeading.textContent="Executions by status this month";
            tile.style.inlineSize="330px";
            const headerHeight=tileHeading.closest("header").clientHeight;
            check(getComputedStyle(cardControls).opacity===(hidesIdleControls ? "0" : "1") &&
                  (!hidesIdleControls || tileHeading.scrollWidth<=tileHeading.clientWidth),
                  "the dashboard view selector shares the visibility of the card actions");
            tileView.focus();
            check(document.activeElement===tileView && getComputedStyle(cardControls).opacity==="1" &&
                  tileHeading.scrollWidth>tileHeading.clientWidth && getComputedStyle(tileHeading).textOverflow==="ellipsis" &&
                  tileHeading.closest("header").clientHeight===headerHeight,
                  `revealing card actions truncates the title without adding a second row (${document.activeElement===tileView}, `+
                  `${getComputedStyle(cardControls).opacity}, ${tileHeading.scrollWidth}/${tileHeading.clientWidth}, `+
                  `${getComputedStyle(tileHeading).textOverflow}, ${tileHeading.closest("header").clientHeight}/${headerHeight}, `+
                  `${tile.clientWidth}/${tileHeading.closest("header").clientWidth}/${cardControls.clientWidth})`);
            tileHeading.textContent=originalTitle;
            tile.style.inlineSize="";
            refresh.focus();
            const chart=tile.querySelector("figure");
            const pie=chart.querySelector(".inv-query-pie");
            const shortPie=pie.getBoundingClientRect().width;
            tile.style.minBlockSize="36rem";
            const tilePadding=parseFloat(getComputedStyle(tile).paddingBottom)+parseFloat(getComputedStyle(tile).borderBottomWidth);
            const timestamp=tile.querySelector("time");
            const centeredChart=()=>{
              const heading=tile.querySelector("header").getBoundingClientRect();
              const plotted=chart.getBoundingClientRect();
              const footer=timestamp.getBoundingClientRect();
              return Math.abs(plotted.top-heading.bottom-(footer.top-plotted.bottom))<1 &&
                Math.abs(tile.getBoundingClientRect().bottom-footer.bottom-tilePadding)<1 &&
                footer.left===heading.left;
            };
            const tallPie=pie.getBoundingClientRect();
            check(centeredChart() && tallPie.width>shortPie && Math.abs(tallPie.width-tallPie.height)<1 &&
                  tallPie.width<=chart.clientWidth+1,
                  "a tall card grows the pie within its width, centers it and keeps the timestamp at the bottom left");
            const legend=chart.querySelector(".inv-query-pie-legend");
            const categories=Array.from(legend.querySelectorAll("button"));
            const sectors=chart.querySelectorAll(".inv-query-pie path");
            check(tileView.value==="pie" && categories[0].getAttribute("aria-label").includes(" · 12 ") && reads===previousReads+1,
                  "refreshing asks for current results and preserves the chart type");
            check(getComputedStyle(legend).display==="flex" && categories.map(button=>button.textContent).join(",")==="Complete,Error,Running" &&
                  sectors.length===2,"the horizontal legend only shows category names and zero values need no sector");
            const tooltip=chart.querySelector(".inv-query-pie-tooltip");
            const tooltipBackground=getComputedStyle(tooltip).backgroundColor;
            sectors[1].dispatchEvent(new PointerEvent("pointerenter"));
            check(!tooltip.hidden && tooltip.textContent.includes("Error · 2"),"hovering a segment reveals its details");
            sectors[1].dispatchEvent(new PointerEvent("pointerleave"));
            check(tooltip.hidden,"leaving a segment dismisses the tooltip");
            categories[2].focus();
            check(!tooltip.hidden && tooltip.textContent.includes("Running · 0 (0%)"),"keyboard focus can read zero-valued categories");
            tileView.value="bar";
            tileView.dispatchEvent(new Event("change"));
            check(chart.dataset.view==="bar" && chart.querySelector(".inv-query-bar span").style.blockSize==="100%",
                  "vertical bars use the measured value for height");
            const axis=chart.querySelector(".inv-query-bar-axis");
            const barList=chart.querySelector("ul");
            const barItems=[...barList.children];
            const tallAxis=axis.getBoundingClientRect().height;
            tile.style.minBlockSize="";
            const shortAxis=axis.getBoundingClientRect().height;
            tile.style.minBlockSize="36rem";
            check([...axis.children].map(label=>label.textContent).join(",")==="12,9,6,3,0" &&
                  getComputedStyle(axis).borderInlineEndWidth==="1px" &&
                  getComputedStyle(barList,"::before").borderBlockStartWidth==="1px" &&
                  !barList.querySelector("strong") && centeredChart() && tallAxis>shortAxis,
                  "vertical bars expand with the card and keep the axes without a permanent row of values");
            const barPopup=chart.querySelector(".inv-query-bar-tooltip");
            const firstBar=barItems[0].querySelector(".inv-query-bar");
            const mark=firstBar.firstElementChild;
            check(barPopup.hidden,"the tooltip is hidden at rest");
            mark.dispatchEvent(new PointerEvent("pointerenter"));
            check(!barPopup.hidden && barPopup.textContent==="Complete · 12 (85.7%)" &&
                  barPopup.getBoundingClientRect().bottom<=mark.getBoundingClientRect().top &&
                  getComputedStyle(barPopup).backgroundColor===tooltipBackground,
                  "the tooltip appears above the bar with its total, percentage and the same treatment as the pie tooltip");
            mark.dispatchEvent(new PointerEvent("pointerleave"));
            check(barPopup.hidden,"leaving the bar hides the tooltip");
            firstBar.click();
            check(document.activeElement===firstBar && firstBar.getAttribute("aria-label")===barPopup.textContent && !barPopup.hidden,
                  "focus reveals the same bar details to the user and assistive technology");
            barItems[2].querySelector(".inv-query-bar").focus();
            check(barPopup.textContent==="Running · 0 (0%)","zero values also have accessible details");
            refresh.focus();
            check(barPopup.hidden,"moving focus away hides the tooltip again");
            tileView.value="horizontal";
            tileView.dispatchEvent(new Event("change"));
            const horizontalRows=chart.querySelector("ul");
            const horizontalTrack=horizontalRows.querySelector(".inv-query-bar");
            const tallRows=horizontalRows.getBoundingClientRect();
            const plotBounds=chart.getBoundingClientRect();
            tile.style.minBlockSize="";
            check(chart.dataset.view==="horizontal" && horizontalTrack.firstElementChild.style.inlineSize==="100%" &&
                  Math.abs(tallRows.height-horizontalRows.getBoundingClientRect().height)<1 &&
                  Math.abs(tallRows.top-plotBounds.top-(plotBounds.bottom-tallRows.bottom))<1,
                  "horizontal bars remain compact and centered when the card grows");
            tileView.value="table";
            tileView.dispatchEvent(new Event("change"));
            const tileBody=tile.querySelector(".inv-dashboard-tile-body");
            const tableFrame=tileBody.querySelector(".inv-query-results");
            const compactTableHeight=tableFrame.getBoundingClientRect().height;
            tile.style.minBlockSize="36rem";
            check(chart.hidden && tableFrame.getBoundingClientRect().height===compactTableHeight &&
                  compactTableHeight<tileBody.clientHeight,
                  "the results table keeps its natural height when the tile grows");
            tile.style.minBlockSize="";
            action(tile,"View SQL");
            const sql=document.querySelector("#inv-query-sql-dialog");
            check(sql.open && sql.querySelector("code").textContent===result.sql && !sql.querySelector("table"),
                  "saved tiles open the same query-only SQL popup");
            sql.querySelector("[data-aux-close]").click();
            sql.getAnimations().forEach(animation=>animation.finish());
            await tick();
            const menu=tile.querySelector("[data-board-tile-menu]");
            menu.focus();
            const menuBounds=menu.getBoundingClientRect();
            const moveBounds=tile.querySelector("[data-board-tile-move]").getBoundingClientRect();
            check(moveBounds.right<menuBounds.left && menuBounds.right===menu.closest("header").getBoundingClientRect().right,
                  "the actions menu is the rightmost control in the card header");
            const saveBounds=saveBoard.getBoundingClientRect();
            const toolbarIcons=[refresh, document.querySelector("[data-board-create]")];
            check(menu.querySelector("svg") && menuBounds.width===menuBounds.height && toolbarIcons.every(icon=>{
              const rect=icon.getBoundingClientRect();
              return rect.width===rect.height && rect.height===saveBounds.height;
            }),"the SVG buttons are square and toolbar icons match Save's height");
            action(tile,"Resize");
            const layoutDialog=document.querySelector("[data-board-layout-dialog]");
            const resizeReduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
            const resizeModalMotion=()=>layoutDialog.getAnimations().find(animation=>animation.transitionProperty==="opacity");
            const finishLayoutDialogMotion=()=>layoutDialog.getAnimations().forEach(animation=>animation.finish());
            const finishResize=async()=>{
              finishLayoutDialogMotion();
              await tick();
              document.querySelectorAll(".inv-dashboard-tile").forEach(card=>card.getAnimations().forEach(animation=>animation.finish()));
            };
            check(layoutDialog.open && layoutDialog.querySelectorAll("select").length===2 && saves.length===1,
                  "the resize dialog only offers width and height");
            check(actionsAlignRight(layoutDialog),"Cancel and Save are aligned to the right in Resize");
            check(resizeReduced ? !resizeModalMotion() : resizeModalMotion()?.effect.getTiming().duration===250,
                  "Resize opens with the existing motion preference");
            const resizeWidth=layoutDialog.querySelector("[data-board-layout-columns]");
            const resizeHeight=layoutDialog.querySelector("[data-board-layout-rows]");
            const resizeSubmit=layoutDialog.querySelector("[data-board-layout-submit]");
            finishLayoutDialogMotion();
            resizeWidth.value="2";
            layoutDialog.querySelector("[data-board-layout-cancel]").click();
            check(resizeReduced ? !layoutDialog.open : resizeModalMotion()?.effect.getTiming().duration===150,
                  "Cancel closes Resize smoothly");
            await finishResize();
            check(saveBoard.disabled && !layoutDialog.open,"Cancel leaves the dashboard dimensions unchanged");
            action(document.querySelector(".inv-dashboard-tile"),"Resize");
            finishLayoutDialogMotion();
            resizeWidth.value="2";
            const oldTileWidth=document.querySelector(".inv-dashboard-tile").getBoundingClientRect().width;
            resizeSubmit.click();
            check(!saveBoard.disabled && !refresh.disabled,"a resize enables Save without blocking Refresh");
            const resizedCards=[...document.querySelectorAll(".inv-dashboard-tile")];
            const resizing=resizedCards.map(card=>card.getAnimations()[0]).filter(Boolean);
            check(resizeReduced ? !resizing.length : resizing.length>1 &&
                  Math.abs(resizedCards[0].getBoundingClientRect().width-oldTileWidth)<1 &&
                  resizing.every(animation=>animation.effect.getTiming().duration===300),
                  "a width change animates the resized card and displaced cards unless motion is reduced");
            await finishResize();
            check(resizedCards[0].getBoundingClientRect().width>oldTileWidth &&
                  document.activeElement===resizedCards[0].querySelector("[data-board-tile-menu]"),
                  "the card reaches its new width and receives focus once the dialog closes");
            action(document.querySelector(".inv-dashboard-tile"),"Resize");
            resizeWidth.value="1";
            resizeSubmit.click();
            check(saveBoard.disabled && !refresh.disabled,"reverting a resize disables Save again");
            await finishResize();
            action(document.querySelector(".inv-dashboard-tile"),"Resize");
            resizeHeight.value="2";
            resizeSubmit.click();
            check(document.querySelector(".inv-dashboard-tile").dataset.rows==="2" &&
                  (resizeReduced || document.querySelector(".inv-dashboard-tile").getAnimations().length),
                  "a height-only change also animates the card");
            await finishResize();
            action(document.querySelector(".inv-dashboard-tile"),"Resize");
            resizeWidth.value="2";
            resizeSubmit.click();
            await finishResize();
            tile=document.querySelector(".inv-dashboard-tile");
            const grip=tile.querySelector("[data-board-tile-move]");
            const boardTiles=dashboardPanel.querySelector("[data-board-tiles]");
            const drop=boardTiles.lastElementChild;
            drop.scrollIntoView({block:"nearest"});
            const bounds=drop.getBoundingClientRect();
            const viewport=dashboardPanel.getBoundingClientRect();
            const x=bounds.left+10, y=Math.max(bounds.top,viewport.top)+10;
            const pointer=(type,clientX,clientY)=>grip.dispatchEvent(new PointerEvent(type,
              {pointerId:1,isPrimary:true,button:0,clientX,clientY,bubbles:true}));
            grip.setPointerCapture=()=>{};
            pointer("pointerdown",x-20,y);
            pointer("pointermove",x,y);
            check(tile.classList.contains("is-moving") && drop.hasAttribute("data-drop"),"drag highlights the drop target");
            pointer("pointercancel",x,y);
            check(boardTiles.firstElementChild===tile && !drop.hasAttribute("data-drop"),"canceling a drag leaves the order intact");
            pointer("pointerdown",x-20,y);
            pointer("pointermove",x,y);
            pointer("pointerup",x,y);
            const ordered=[...document.querySelectorAll(".inv-dashboard-tile")];
            tile=ordered[2];
            check(!layoutDialog.open && saves.length===1 && refreshes.length===3 && !saveBoard.disabled && !refresh.disabled &&
                  tile.querySelector("h3").textContent.trim()==="By status" &&
                  getComputedStyle(tile).gridColumnEnd==="span 2" && getComputedStyle(tile).gridRowEnd==="span 2" &&
                  document.activeElement===tile.querySelector("[data-board-tile-move]") && !drop.hasAttribute("data-drop"),
                  "dropping moves the tile in the draft and preserves its size and focus");
            check(!dashboardPanel.querySelector("[data-board-status]").textContent &&
                  dashboardPanel.querySelector("[data-board-announcement].u-VisuallyHidden").textContent.includes("moved to"),
                  "the move is announced without creating a visible status above the cards");
            document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowLeft",bubbles:true}));
            check(boardTiles.children[1].querySelector("h3").textContent.trim()==="By status","arrow keys also reorder a focused tile");
            document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowRight",bubbles:true}));
            tile=boardTiles.lastElementChild;
            dashboardPanel.style.inlineSize="320px";
            resizeObservers.get(boardTiles)();
            check(getComputedStyle(tile).gridColumnStart==="1" && getComputedStyle(tile).gridColumnEnd==="span 1" &&
                  getComputedStyle(tile).gridRowEnd==="span 2",
                  "a wide visualization fits one column on narrow screens while keeping its requested height");
            dashboardPanel.style.inlineSize="";
            resizeObservers.get(boardTiles)();
            refresh.click();
            confirmRefresh.querySelector("[data-board-refresh-start]").click();
            check(progress.open && saveBoard.disabled,"running Refresh prevents simultaneous Save");
            for(let i=0;i<3;i++) { finishRefresh(); await tick(); }
            progress.querySelector("[data-board-progress-close]").click();
            check(!saveBoard.disabled && !refresh.disabled && boardTiles.lastElementChild.querySelector("h3").textContent.trim()==="By status" &&
                  saves.length===1,"refresh reloads results and keeps the pending card layout");
            action(boardTiles.firstElementChild,"Delete");
            const removal=document.querySelector("[data-board-remove-dialog]");
            check(removal.open && removal.textContent.includes("Completed executions") && saves.length===1,"remove prompts for confirmation");
            check(actionsAlignRight(removal),"Cancel and Delete are aligned to the right");
            removal.querySelector("[data-board-remove-cancel]").click();
            check(!removal.open && document.querySelectorAll(".inv-dashboard-tile").length===3,"cancel keeps the visualization");
            action(boardTiles.firstElementChild,"Delete");
            removal.querySelector("[data-board-remove-confirm]").click();
            check(!removal.open && document.querySelectorAll(".inv-dashboard-tile").length===2 && saves.length===1,"confirmed removal stays a draft");
            const rename=document.querySelector("[data-board-rename-dialog]");
            const openDelete=rename.querySelector("[data-board-delete-open]");
            const renamedTitle="Document statuses this month";
            boardTiles.querySelector('[data-board-tile-title="7"]').click();
            check(rename.open && rename.querySelector("h2").textContent==="Rename visualization" &&
                  rename.querySelector("input").value==="By status" && getComputedStyle(openDelete).display==="none",
                  "the visualization title opens rename without a dashboard delete action");
            rename.querySelector("input").value=" ";
            rename.querySelector("[data-board-rename-submit]").click();
            check(rename.open && rename.textContent.includes("Enter a visualization title"),"blank visualization names are rejected");
            rename.querySelector("input").value="  "+renamedTitle+"  ";
            rename.querySelector("[data-board-rename-submit]").click();
            check(!rename.open && document.activeElement.textContent.trim()===renamedTitle && saves.length===1 && !saveBoard.disabled,
                  "Rename changes the draft and restores focus to the updated title");
            selected().dispatchEvent(new MouseEvent("dblclick",{bubbles:true}));
            check(rename.open && rename.querySelector("input").value==="Quality","double-click opens rename with the current name");
            check(actionsAlignRight(rename),"Cancel and Rename are aligned to the right");
            check(openDelete.offsetLeft < rename.querySelector("[data-board-rename-cancel]").offsetLeft,
                  "Delete dashboard is placed before Cancel");
            rename.querySelector("input").value="operations";
            rename.querySelector("[data-board-rename-submit]").click();
            await tick();
            check(rename.open && selected().textContent==="Quality" && rename.textContent.includes("already exists"),
                  "duplicate name keeps the rename dialog open with a clear error");
            rename.querySelector("[data-board-rename-cancel]").click();
            title.click();
            check(rename.open && rename.querySelector("input").value==="Quality","clicking the active dashboard heading opens rename");
            const longName="Quality review for operational monitoring and monthly verification across all business units";
            rename.querySelector("input").value="  "+longName+"  ";
            rename.querySelector("[data-board-rename-submit]").click();
            await tick();
            const tabLabel=selected().querySelector("span");
            check(!rename.open && selected().title===longName && title.textContent.trim()===longName && !saveBoard.disabled &&
                  getComputedStyle(tabLabel).textOverflow==="ellipsis" && tabLabel.scrollWidth>tabLabel.clientWidth,
                  "rename updates the heading and tab, and long tab labels truncate visually while keeping their full value");
            selected().dispatchEvent(new KeyboardEvent("keydown",{key:"F2",bubbles:true}));
            check(rename.open && rename.querySelector("input").value===longName,"F2 shows the full dashboard name");
            rename.querySelector("[data-board-rename-cancel]").click();
            const earlierTabs=tabNav.querySelector("[data-board-tabs-previous]");
            const laterTabs=tabNav.querySelector("[data-board-tabs-next]");
            check(earlierTabs.hidden && laterTabs.hidden,"tabs that fit need no scrolling buttons");
            tabNav.style.inlineSize="210px";
            resizeObservers.get(tabNav)();
            tabs.scrollLeft=0;
            tabs.dispatchEvent(new Event("scroll"));
            check(getComputedStyle(tabs).scrollbarWidth==="none" && [earlierTabs,laterTabs].every(button=>
                    !button.hidden && button.offsetWidth===button.offsetHeight && button.querySelector("svg")) &&
                  earlierTabs.getAttribute("aria-disabled")==="true" && laterTabs.getAttribute("aria-disabled")==="false",
                  "overflowing tabs use square arrow buttons with no visible scrollbar");
            const wheel=new WheelEvent("wheel",{deltaY:1000,cancelable:true});
            tabs.dispatchEvent(wheel);
            tabs.dispatchEvent(new Event("scroll"));
            check(wheel.defaultPrevented && tabs.scrollLeft>0 && laterTabs.getAttribute("aria-disabled")==="true",
                  "the wheel scrolls the tab list until it reaches the end");
            const endWheel=new WheelEvent("wheel",{deltaY:100,cancelable:true});
            tabs.dispatchEvent(endWheel);
            check(!endWheel.defaultPrevented,"the tab strip releases the wheel at the edge");
            const rangeEnd=tabs.scrollLeft;
            const scrollTabsTo=tabs.scrollTo;
            let arrowScroll;
            tabs.scrollTo=function(options) {
              arrowScroll=options;
              scrollTabsTo.call(this,{...options,behavior:"instant"});
            };
            earlierTabs.click();
            tabs.scrollTo=scrollTabsTo;
            check(tabs.scrollLeft<rangeEnd && arrowScroll?.behavior===(resizeReduced ? "instant" : "smooth"),
                  "the earlier button reveals previous tabs with the appropriate motion preference");
            earlierTabs.focus({preventScroll:true});
            tabNav.style.inlineSize="";
            resizeObservers.get(tabNav)();
            check(earlierTabs.hidden && laterTabs.hidden && document.activeElement===selected(),
                  "when the tabs fit again, the selected tab keeps keyboard focus");
            operations.click();
            await tick();
            check(saveBoard.disabled,"draft toolbar state belongs to the selected dashboard");
            tabs.lastElementChild.click();
            await tick();
            check(!saveBoard.disabled && document.querySelectorAll(".inv-dashboard-tile").length===2,"returning restores the unsaved draft");
            failSave=true;
            saveBoard.click();
            await tick();
            check(!saveBoard.disabled && dashboardPanel.textContent.includes("Fixture save failed"),"failed save keeps the draft available");
            failSave=false;
            saveBoard.click();
            await tick();
            const [moved,removed,renamed]=saves.at(-1);
            check(saveBoard.disabled && !refresh.disabled && moved.action==="layout" && moved.tileId===7 && moved.beforeTileId===null &&
                  moved.columnSpan===2 && moved.rowSpan===2 && removed.action==="remove" && removed.tileId===8 &&
                  renamed.action==="rename_tile" && renamed.tileId===7 && renamed.title===renamedTitle &&
                  boardTiles.querySelector('[data-board-tile-title="7"]').textContent.trim()===renamedTitle &&
                  document.querySelectorAll(".inv-dashboard-tile").length===2,
                  "one Save persists the layout, removal and renamed visualization in order");
            check(!dashboardPanel.querySelector("[data-board-status]").textContent.trim(),
                  "successful saving clears the dashboard status above the cards");
            pendingPins=[{id:"draft-apex-123",turnId:"TURN",title:"From another page",presentation:"pie",result}];
            for(let attempt=0;attempt<2;attempt++) {
              operations.click();
              await tick();
              tabs.lastElementChild.click();
              await tick();
              check(!saveBoard.disabled && !refresh.disabled && document.querySelectorAll('[data-board-tile-menu="draft-apex-123"]').length===1,
                    "a cross-page pin becomes one pending operation after repeated cached reads");
            }
            pendingPins=[];
            operations.click();
            await tick();
            tabs.lastElementChild.click();
            await tick();
            check(saveBoard.disabled && !refresh.disabled && !dashboardPanel.textContent.includes("From another page"),
                  "a consumed cross-page pin clears stale draft state on the next cached read");
            title.click();
            openDelete.click();
            const deleteDialog=document.querySelector("[data-board-delete-dialog]");
            const cancelDelete=deleteDialog.querySelector("[data-board-delete-cancel]");
            const confirmDelete=deleteDialog.querySelector("[data-board-delete-confirm]");
            check(deleteDialog.open && deleteDialog.textContent.includes(longName) && document.activeElement===cancelDelete,
                  "deletion names the selected board and initially focuses Cancel");
            cancelDelete.click();
            check(!deleteDialog.open && rename.open && deletes.length===0 && selected().textContent===longName,
                  "canceling returns to Rename without deleting");
            openDelete.click();
            failDelete=true;
            confirmDelete.click();
            await tick();
            check(deleteDialog.open && !confirmDelete.disabled && deleteDialog.textContent.includes("Fixture delete failed") &&
                  selected().textContent===longName,"a failed deletion keeps the board and allows retry");
            failDelete=false;
            confirmDelete.click();
            confirmDelete.click();
            await tick();
            check(!deleteDialog.open && !rename.open && deletes.join(",")==="2,2" && tabs.children.length===1 &&
                  selected().textContent==="Operations" && location.hash==="#dashboard-1",
                  "confirmed deletion removes the selected board once and selects the remaining board");
            title.click();
            openDelete.click();
            confirmDelete.click();
            await tick();
            check(tabNav.hidden && tabs.children.length===0 && title.disabled && !location.hash &&
                  dashboardPanel.textContent.includes("Create a dashboard"),"deleting the last board restores the empty state");
            document.body.dataset.outcome="pass";
          } catch(e) { document.body.dataset.outcome=e.message; }
        }, 40);
        """
        markup = query_launcher_markup() + """
          <style>.u-VisuallyHidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }</style>
          <section id="inv-dashboard-test-region" class="t-Region">
            <header class="t-Region-header"><h1>Dashboards</h1><div class="t-Region-headerItems--buttons"></div></header>
          </section>
          <footer id="t_Footer" style="position:fixed;inset:auto 0 0;height:36px"></footer>
        """
        for reduced_motion in (False, True):
            with self.subTest(reduced_motion=reduced_motion):
                self.run_controls(("00015",), script, markup, reduced_motion=reduced_motion)

    def test_dashboard_only_scrolls_inside_the_grid_with_apex_padding(self):
        harness = """
        const board = document.querySelector("[data-dashboard-page]");
        document.querySelector(".t-Region-body").append(board);
        const tiles = Array.from({length:12}, (_, index) => ({
          id:index+1, title:"Execution count " + index, presentation:"total",
          result:{status:"ok", filters:{metric:"executions"}, rows:[{group:"Total", value:10}]}
        }));
        window.apex = {server:{process:async (name, data) => {
          if (name!=="MANAGE_INV_DASHBOARDS") throw Error(name);
          if (data.x01==="list") return {dashboards:[{id:1,name:"Operations"},{id:2,name:"Quality"}]};
          if (data.x01==="read") return {id:1,name:"Operations",tiles};
          throw Error("Unexpected request");
        }}};
        setTimeout(() => {
          try {
            const page = document.scrollingElement;
            const grid = document.querySelector("#inv-dashboard-panel");
            const tilesGrid = document.querySelector("[data-board-tiles]");
            const tabs = document.querySelector("[data-board-tabs]").parentElement;
            const footer = document.querySelector("#t_Footer");
            const main = document.querySelector(".t-Body-main");
            const content = document.querySelector(".t-Body-contentInner");
            const region = document.querySelector(".t-Region");
            const header = region.querySelector(".t-Region-header");
            const check = (condition, message) => { if (!condition) throw Error(message); };
            function checkLayout() {
              check(page.scrollHeight<=page.clientHeight+1, "APEX padding must not create a second scrollbar");
              check(grid.clientHeight>0 && grid.scrollHeight>grid.clientHeight, "the dashboard grid remains scrollable");
              const tabBox = tabs.getBoundingClientRect();
              const panelBox = grid.getBoundingClientRect();
              const mainBox = main.getBoundingClientRect();
              const contentBox = content.getBoundingClientRect();
              const headerBox = header.getBoundingClientRect();
              const title = document.querySelector(".t-Region-title .inv-dashboard-title-button > span");
              const tile = tilesGrid.querySelector(".inv-dashboard-tile");
              check(title.getBoundingClientRect().left===tile.getBoundingClientRect().left,
                    "the dashboard title aligns with the first visualization");
              const footerGap = footer.getBoundingClientRect().top - tabBox.bottom;
              check(footerGap<=0 && footerGap>=-1,
                    "the dashboard tabs sit directly against the footer");
              check(tabBox.left===mainBox.left && tabBox.right===mainBox.right &&
                    tabs.querySelector("[role=tablist]").getBoundingClientRect().right===mainBox.right &&
                    page.scrollWidth===page.clientWidth,
                    "the tab bar and list span the full main area without horizontal page scrolling");
              const frameStyle = getComputedStyle(region);
              check(headerBox.left-contentBox.left===17 && contentBox.right-headerBox.right===17 &&
                    frameStyle.borderTopLeftRadius==="12px" && frameStyle.borderTopRightRadius==="12px",
                    "the header keeps the inset and rounded top corners of the report");
              const [firstTab, secondTab] = tabs.querySelectorAll('[role="tab"]');
              check(Math.abs(firstTab.getBoundingClientRect().left-tabBox.left)<=1,
                    "the first tab starts at the content edge");
              const divider = getComputedStyle(secondTab);
              check(firstTab.getBoundingClientRect().right===secondTab.getBoundingClientRect().left &&
                    parseFloat(divider.borderInlineStartWidth)>0 && divider.borderInlineStartColor==="rgb(203, 197, 191)",
                    "adjacent tabs meet at a gray divider");
              check(panelBox.right===headerBox.right && panelBox.right-tilesGrid.getBoundingClientRect().right>=16,
                    "the scrollbar is at the content edge with space beside the cards");
              grid.scrollTop = 100;
              check(grid.scrollTop>0 && page.scrollTop===0 && tabs.getBoundingClientRect().top===tabBox.top &&
                    tabs.getBoundingClientRect().bottom<=footer.getBoundingClientRect().top+1,
                    "scrolling the grid keeps the tabs and page in place");
            }
            checkLayout();
            content.style.maxInlineSize = "calc(100% - 6rem)";
            document.querySelector("#t_Header").style.blockSize = "calc(100dvh - 315px)";
            window.dispatchEvent(new Event("resize"));
            checkLayout();
            document.body.dataset.outcome = "pass";
          } catch (error) { document.body.dataset.outcome = error.message; }
        }, 30);
        """
        chrome = """
          <style>
            body { margin: 0; }
            #t_Header { block-size: 60px; }
            .t-Body-main { padding-block-end: 44px; }
            .t-Body-contentInner, .t-Region-body { padding: 16px; }
            .t-Body-contentInner { box-sizing: border-box; margin-inline: auto; }
            .t-Region { border: 1px solid; margin-block-end: 16px; }
            .t-Region-header { block-size: 56px; }
            .t-Region-headerItems--title { padding-inline-start: 12px; }
            .t-Region-title { margin: 0; }
            .u-VisuallyHidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
            #t_Footer { position: fixed; inset: auto 0 0; block-size: 40px; }
          </style>
          <header id="t_Header"></header>
          <div class="t-Body-main">
            <main><div class="t-Body-contentInner">
              <section class="t-Region">
                <header class="t-Region-header">
                  <div class="t-Region-headerItems--title"><h1 class="t-Region-title">Dashboards</h1></div>
                </header>
                <div class="t-Region-body"></div>
              </section>
            </div></main>
          </div>
          <footer id="t_Footer"></footer>
        """
        self.run_controls(("00015",), harness, chrome + query_launcher_markup())

    def test_dashboard_drops_visualization_into_empty_cell(self):
        script = """
        const dashboard=document.querySelector("[data-dashboard-page]");
        document.querySelector(".t-Region").append(dashboard);
        const tiles=[{id:1,title:"Executions by status"},{id:2,title:"Completed executions"},{id:3,title:"Last 30 days"}];
        const requests=[];
        window.apex={server:{process:async(name,data)=>{
          if(name!=="MANAGE_INV_DASHBOARDS") throw Error("Unexpected request");
          if(data.x01==="list") return {dashboards:[{id:1,name:"Operations"}]};
          if(data.x01==="read") return {id:1,name:"Operations",tiles};
          if(data.x01==="save") {
            const [operation]=data.f01.map(JSON.parse);
            requests.push(operation);
            const {gridColumn,gridRow}=operation;
            Object.assign(tiles.find(tile=>tile.id===operation.tileId),{gridColumn,gridRow});
            return {saved:true};
          }
          throw Error("Unexpected dashboard action");
        }}};
        setTimeout(async()=>{
          try {
            const check=(condition,message)=>{if(!condition) throw Error(message);};
            const card=id=>dashboard.querySelector(`[data-board-tile-id="${id}"]`);
            const handle=card(3).querySelector("[data-board-tile-move]");
            const save=document.querySelector("[data-board-save]");
            check(card(2).dataset.gridColumn==="2" && card(3).dataset.gridColumn==="3" && save.disabled,
                  "legacy tiles fill the first row and start with no draft");
            const center=node=>{
              const rect=node.getBoundingClientRect();
              return [rect.left+rect.width/2,rect.top+rect.height/2];
            };
            const pointer=(type,[clientX,clientY])=>handle.dispatchEvent(new PointerEvent(type,
              {pointerId:1,button:0,isPrimary:true,clientX,clientY,bubbles:true}));
            handle.setPointerCapture=()=>{};
            const origin=center(handle);
            pointer("pointerdown",origin);
            pointer("pointermove",[origin[0]-10,origin[1]]);
            const guide=dashboard.querySelector('[data-board-drop-column="2"][data-board-drop-row="2"]');
            check(guide,"dragging reveals an actual cell in the empty second row under the middle card");
            const destination=center(guide);
            pointer("pointermove",destination);
            check(guide.hasAttribute("data-drop"),"the free slot under the middle card is targeted");
            pointer("pointerup",destination);
            const middle=card(2).getBoundingClientRect(), moved=card(3).getBoundingClientRect();
            check(!save.disabled && !requests.length && card(3).dataset.gridRow==="2" && card(3).dataset.gridColumn==="2" &&
                  Math.abs(middle.left-moved.left)<1 && moved.top>middle.bottom,
                  "dropping puts the card below the middle card with a visual gap above");
            save.click();
            await new Promise(resolve=>setTimeout(resolve,0));
            check(save.disabled && requests.length===1 && requests[0].action==="layout" && requests[0].tileId===3 &&
                  requests[0].gridColumn===2 && requests[0].gridRow===2 && card(3).dataset.gridColumn==="2" && card(3).dataset.gridRow==="2",
                  "Save sends the coordinates and the cached response restores them");
            card(3).querySelector("[data-board-tile-move]").dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowDown",bubbles:true}));
            check(!save.disabled && card(3).dataset.gridColumn==="2" && card(3).dataset.gridRow==="3",
                  "the keyboard can place the card in the next empty row");
            document.body.dataset.outcome="pass";
          } catch(e) { document.body.dataset.outcome=e.message; }
        }, 40);
        """
        self.run_controls(("00015",), script, query_launcher_markup() + """
          <section class="t-Region">
            <header class="t-Region-header"><h1>Dashboards</h1></header>
          </section>
        """)

    def test_query_agent_launcher_opens_on_settings_and_restores_focus(self):
        script = """
        const requests=[];
        let answer;
        let stored=[];
        window.apex={server:{process:(name,data)=>{
          if(name==="RESTORE_QUERY_CONVERSATION") return Promise.resolve({conversationId:"first",
            conversations:[{id:"first",title:"Earlier conversation"}],turns:stored});
          requests.push({name,data});
          return new Promise(resolve=>{answer=result=>{
            if(name==="ASK_QUERY_AGENT" && result.status==="ok") stored=[...stored,{question:data.x01,result}];
            resolve(result);
          };});
        }}};
        setTimeout(async()=>{
          try {
            const check=(condition,message)=>{if(!condition) throw Error(message);};
            const tick=()=>new Promise(resolve=>setTimeout(resolve,0));
            const launcher=document.querySelector(".inv-query-launcher");
            const dialog=document.querySelector("#inv-query-dialog");
            const header=document.querySelector("#t_Header");
            const footer=document.querySelector("#t_Footer");
            const main=document.querySelector("#t_Body_main");
            const question=dialog.querySelector("textarea");
            const send=dialog.querySelector("[data-query-send]");
            const heading=dialog.querySelector("h2");
            const create=dialog.querySelector("[data-query-create]");
            const sessions=dialog.querySelector("#inv-query-conversations");
            const sessionsToggle=dialog.querySelector("[data-query-sessions]");
            const close=dialog.querySelector("[data-query-close]");
            const expand=dialog.querySelector("[data-query-expand]");
            const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
            const opacityMotion=()=>dialog.getAnimations().find(animation=>animation.transitionProperty==="opacity");
            check(!launcher.hidden && launcher.getBoundingClientRect().bottom<=(footer.getBoundingClientRect().top),
                  "launcher stays above the footer");
            launcher.click();
            check(dialog.open && document.activeElement===question && !requests.length &&
                  getComputedStyle(launcher).visibility==="hidden",
                  "opening hides the launcher and focuses the question without a provider request");
            check(reduced ? !opacityMotion() : opacityMotion()?.effect.getTiming().duration===250,
                  "opening uses the expected motion preference");
            dialog.getAnimations().forEach(animation=>animation.finish());
            await tick();
            const bounds=dialog.getBoundingClientRect();
            const input=question.getBoundingClientRect();
            const icon=send.getBoundingClientRect();
            const field=question.parentElement.getBoundingClientRect();
            check(heading.textContent.trim()==="AI Assistant" && heading.previousElementSibling===sessionsToggle &&
                  sessionsToggle.classList.contains("t-Button--headerTree") &&
                  sessionsToggle.querySelector(".t-Header-controlsIcon[aria-hidden=true]") && expand.nextElementSibling===close &&
                  expand.getBoundingClientRect().right<close.getBoundingClientRect().left &&
                  create.closest("details"),"conversations open from the title area and Minimize is on the far right");
            const assistantHeader=getComputedStyle(heading.closest("header"));
            const menuLines=getComputedStyle(sessionsToggle.querySelector(".t-Header-controlsIcon"),"::before");
            check(assistantHeader.backgroundColor==="rgb(247, 245, 243)" && getComputedStyle(heading).color==="rgb(41, 39, 36)" &&
                  getComputedStyle(dialog).backgroundColor==="rgb(255, 255, 255)" &&
                  getComputedStyle(sessionsToggle).backgroundColor==="rgba(0, 0, 0, 0)" &&
                  menuLines.width==="12px" && menuLines.backgroundColor==="rgb(41, 39, 36)",
                  "the assistant uses a soft gray header, white canvas and dark native navigation icon");
            check(bounds.top>=header.getBoundingClientRect().bottom &&
                  bounds.top-header.getBoundingClientRect().bottom<=24 &&
                  footer.getBoundingClientRect().top-bounds.bottom>=0 &&
                  footer.getBoundingClientRect().top-bounds.bottom<=24,
                  "the drawer spans the height between header and footer");
            check(bounds.bottom-field.bottom<=54 && icon.top>field.top && icon.bottom<field.bottom &&
                  icon.left>input.right && icon.right<field.right && send.querySelector("svg") &&
                  !send.textContent.trim() && question.getAttribute("aria-label")==="Question" && !question.labels.length &&
                  question.placeholder==="Ask a question…" && question.getAttribute("aria-describedby")==="inv-query-limit" &&
                  !dialog.querySelector("#inv-query-chat-privacy"),
                  "the composer is at the bottom with its icon to the right of the text and inside the field");
            check(!dialog.querySelector("#inv-query-count") && dialog.querySelector("#inv-query-limit").classList.contains("u-VisuallyHidden"),
                  "the question limit is available to assistive technology without a visual counter");
            const resizeQuestion=rows=>{
              question.value=Array.from({length:rows},()=>"Line").join("\\n");
              question.dispatchEvent(new Event("input"));
              return question.clientHeight;
            };
            const three=resizeQuestion(3);
            const five=resizeQuestion(5);
            check(three>input.height && five>three && question.scrollHeight<=five+1 &&
                  resizeQuestion(7)===five && question.scrollHeight>five,
                  "the composer grows to five rows before the scrollbar to the left of Send is needed");
            question.value="x".repeat(question.maxLength+1);
            question.dispatchEvent(new Event("input"));
            send.click();
            check(question.maxLength===500 && send.disabled && !requests.length &&
                  dialog.querySelector(".inv-query-composer [role=status]").textContent.includes("500"),
                  "the limit guards against a programmatically oversized question");
            expand.click();
            dialog.getAnimations().forEach(animation=>animation.finish());
            const expanded=dialog.getBoundingClientRect();
            const expandedStyle=getComputedStyle(dialog);
            const rootWidth=document.documentElement.clientWidth;
            const mainLeft=main.getBoundingClientRect().left;
            const gutter=Math.max(16,(rootWidth-mainLeft-1504)/2);
            check(Math.abs(expanded.left-mainLeft-gutter)<=1 &&
                  Math.abs(expanded.top-header.getBoundingClientRect().bottom-16)<=1 &&
                  Math.abs(expanded.bottom-footer.getBoundingClientRect().top)<=1 &&
                  Math.abs(rootWidth-expanded.right-gutter)<=1 &&
                  expandedStyle.borderTopWidth==="1px" && expandedStyle.borderTopLeftRadius==="12px" &&
                  expandedStyle.borderTopRightRadius==="12px" &&
                  expandedStyle.boxShadow==="none" &&
                  expanded.width>bounds.width && expand.getAttribute("aria-label")==="Restore side panel" &&
                  !sessions.hidden && sessions.getBoundingClientRect().right<=dialog.querySelector(".inv-query-chat").getBoundingClientRect().left,
                  "maximizing matches the inset content width and rounded top corners");
            const workspace=sessions.parentElement;
            const finishSessions=()=>{
              getComputedStyle(sessions).opacity;
              [...sessions.getAnimations(), ...workspace.getAnimations()].forEach(animation=>animation.finish());
            };
            const sidebarMotion=()=>sessions.getAnimations().find(animation=>animation.transitionProperty==="translate");
            finishSessions();
            sessionsToggle.click();
            check(sessions.hidden && sessions.inert && sessionsToggle.getAttribute("aria-expanded")==="false" &&
                  (reduced ? !sidebarMotion() : sidebarMotion()?.effect.getTiming().duration===350),
                  "collapsing conversations animates the exit and immediately removes inactive controls from keyboard navigation");
            finishSessions();
            sessionsToggle.click();
            check(!sessions.hidden && !sessions.inert && sessionsToggle.getAttribute("aria-expanded")==="true" &&
                  (reduced ? !sidebarMotion() : sidebarMotion()?.effect.getTiming().duration===400),
                  "expanding conversations restores access and respects the motion preference");
            finishSessions();
            question.click();
            check(dialog.open && !sessions.hidden && sessionsToggle.getAttribute("aria-expanded")==="true",
                  "clicking the composer keeps conversations open in the maximized assistant");
            expand.click();
            dialog.getAnimations().forEach(animation=>animation.finish());
            check(Math.abs(dialog.getBoundingClientRect().width-bounds.width)<1 && sessions.hidden,
                  "restoring maximized chat returns it to the side panel");
            sessionsToggle.click();
            const conversationsHeading=sessions.querySelector("h3");
            check(getComputedStyle(sessions).backgroundColor===getComputedStyle(dialog).backgroundColor &&
                  getComputedStyle(sessions).color===assistantHeader.color &&
                  parseFloat(getComputedStyle(heading).fontSize)>parseFloat(getComputedStyle(conversationsHeading).fontSize),
                  "conversations share the white chat surface and keep the title hierarchy");
            conversationsHeading.click();
            check(!sessions.hidden,"clicking inside conversations keeps the sidebar open");
            question.click();
            check(sessions.hidden && sessions.inert && dialog.open && sessionsToggle.getAttribute("aria-expanded")==="false",
                  "clicking the composer collapses conversations and leaves the chat open");
            sessionsToggle.click();
            dialog.dispatchEvent(new PointerEvent("pointerdown",{clientX:0,clientY:0}));
            dialog.dispatchEvent(new MouseEvent("click",{clientX:0,clientY:0}));
            check(sessions.hidden && dialog.open,"the backdrop dismisses conversations before the assistant");
            question.value="How many executions completed?";
            question.dispatchEvent(new Event("input"));
            send.click();
            const outgoing=dialog.querySelector(".inv-query-question");
            const typing=dialog.querySelector(".inv-query-typing");
            check(requests.length===1 && requests[0].name==="ASK_QUERY_AGENT" &&
                  requests[0].data.x01===outgoing.textContent && question.value==="" && send.disabled && create.disabled,
                  "the floating chat uses the application query callback");
            check(typing.querySelectorAll("i").length===3 && !dialog.querySelector(".inv-query-answer"),
                  "the question appears immediately with a pending indicator");
            check(reduced ? !outgoing.getAnimations().length && !typing.querySelector("i").getAnimations().length :
                  outgoing.getAnimations().some(animation=>animation.effect.getTiming().duration===500) &&
                  typing.querySelector("i").getAnimations()[0]?.effect.getTiming().duration===1200,
                  "messages and typing dots preserve the reference motion and reduced-motion fallback");
            close.click();
            check(reduced ? !dialog.open : dialog.open && opacityMotion()?.effect.getTiming().duration===150,
                  "exit keeps the dialog open for its transition unless motion is reduced");
            dialog.getAnimations().forEach(animation=>animation.finish());
            await tick();
            check(!dialog.open && document.activeElement===launcher && getComputedStyle(launcher).visibility==="visible",
                  "closing restores the launcher and returns focus to it");
            answer({status:"ok",sql:"select count(*) from inv_ai_monitoring",filters:{metric:"executions",dimension:"none"},rows:[{value:8}]});
            await tick();
            check(document.activeElement===launcher,"a late response leaves focus on the closed launcher");
            launcher.click();
            check(dialog.open && dialog.querySelector(".inv-query-answer strong").textContent==="8" &&
                  getComputedStyle(dialog.querySelector(".inv-query-total")).textAlign==="center" &&
                  !dialog.querySelector(".inv-query-typing") && !dialog.querySelector("[role=status]").textContent,
                  "reopening preserves the reply without a separate success message");
            dialog.getAnimations().forEach(animation=>animation.finish());
            dialog.dispatchEvent(new PointerEvent("pointerdown",{clientX:0,clientY:0}));
            dialog.dispatchEvent(new MouseEvent("click",{clientX:0,clientY:0}));
            dialog.getAnimations().forEach(animation=>animation.finish());
            await tick();
            check(!dialog.open && dialog.querySelector(".inv-query-answer strong").textContent==="8",
                  "clicking outside minimizes without clearing the conversation");
            stored=[...stored,{question:"Question from another window",result:{status:"ok",
              filters:{metric:"executions",dimension:"none"},rows:[{value:2}]}}];
            launcher.click();
            await tick();
            check(dialog.querySelector(".inv-query-turn:last-child .inv-query-question").textContent==="Question from another window",
                  "reopening refreshes turns saved by another window in the same session");
            [...dialog.querySelectorAll(".inv-query-result-heading button")].find(button=>button.textContent==="SQL").click();
            const sql=document.querySelector("#inv-query-sql-dialog");
            const sqlOpacity=()=>sql.getAnimations().find(animation=>animation.transitionProperty==="opacity");
            check(sql.open && (reduced ? !sqlOpacity() : sqlOpacity()?.effect.getTiming().duration===250),
                  "the SQL modal opens with the requested motion preference");
            sql.getAnimations().forEach(animation=>animation.finish());
            sql.dispatchEvent(new Event("cancel",{cancelable:true}));
            check(reduced ? !sql.open : sql.open && sqlOpacity()?.effect.getTiming().duration===150,
                  "Escape closes the SQL window with the same smooth exit as the X");
            sql.getAnimations().forEach(animation=>animation.finish());
            await tick();
            check(!sql.open && dialog.open,"closing the SQL window leaves the assistant open");
            dialog.getAnimations().forEach(animation=>animation.finish());
            const cancel=new Event("cancel",{cancelable:true});
            dialog.dispatchEvent(cancel);
            check(cancel.defaultPrevented && (reduced ? !dialog.open : dialog.dataset.motion==="closing"),
                  "Escape uses the same close transition");
            dialog.getAnimations().forEach(animation=>animation.finish());
            await tick();
            check(!dialog.open && !dialog.hasAttribute("data-motion") && document.activeElement===launcher,
                  "closing resets the motion state");
            document.body.dataset.outcome="pass";
          } catch(e) { document.body.dataset.outcome=e.message; }
        }, 40);
        """
        chrome = ('<header id="t_Header" style="position:fixed;inset:0 0 auto;height:64px"></header>'
                  '<main id="t_Body_main" style="margin-left:196px"></main>'
                  '<footer id="t_Footer" style="position:fixed;inset:auto 0 0;height:50px"></footer>')
        for reduced_motion in (False, True):
            with self.subTest(reduced_motion=reduced_motion):
                self.run_controls(("00010",), script, chrome + query_launcher_markup(), reduced_motion=reduced_motion)

    def test_query_agent_preserves_its_view_across_a_page_reload(self):
        harness = """
        const restoreRequests = [];
        const draft = "  Una pregunta sin enviar.\\nCon dos líneas.  ";
        window.apex = {server:{process:async (name, data) => {
          if (name!=="RESTORE_QUERY_CONVERSATION") throw Error(name);
          restoreRequests.push(data.x01);
          return {conversationId:data.x01 || "recent", maxQuestionChars:history.state?.proofPhase ? 10 : 750, turns:[], conversations:[
            {id:"recent", title:"Recent conversation"}, {id:"older", title:"Earlier conversation"}
          ]};
        }}};
        setTimeout(async () => {
          try {
            const check = (condition, message) => { if (!condition) throw Error(message); };
            const tick = () => new Promise(resolve => setTimeout(resolve,0));
            const dialog = document.querySelector("#inv-query-dialog");
            const launcher = document.querySelector(".inv-query-launcher");
            const conversations = dialog.querySelector("#inv-query-conversations");
            const expand = dialog.querySelector("[data-query-expand]");
            const toggle = dialog.querySelector("[data-query-sessions]");
            const question = dialog.querySelector("textarea");
            const send = dialog.querySelector("[data-query-send]");
            const phase = history.state?.proofPhase;
            if (!phase) {
              check(!dialog.open, "a new page starts with the assistant minimized");
              launcher.click();
              expand.click();
              await tick();
              conversations.querySelector('[data-conversation-id="older"]').click();
              await tick();
              toggle.click();
              check(question.maxLength===750,"the composer uses the configured maximum");
              question.value=draft;
              question.dispatchEvent(new Event("input"));
              history.replaceState({...history.state, proofPhase:"expanded"}, "");
              location.reload();
              return;
            }
            if (phase==="expanded") {
              check(dialog.open && dialog.dataset.layout==="expanded" && conversations.hidden &&
                    expand.getAttribute("aria-label")==="Restore side panel" &&
                    restoreRequests[0]==="older" &&
                    conversations.querySelector('[data-conversation-id="older"][aria-current=true]'),
                    "reload restores the maximized chat, collapsed history and selected conversation");
              check(question.value===draft && question.maxLength===10 && send.disabled &&
                    question.getAttribute("aria-invalid")==="true",
                    "reload preserves the full unsent draft and blocks sending when the configured limit shrank");
              question.value="Short";
              question.dispatchEvent(new Event("input"));
              check(!send.disabled && !question.hasAttribute("aria-invalid"),"editing to fit the new limit enables Send");
              expand.click();
              toggle.click();
              history.replaceState({...history.state, proofPhase:"compact"}, "");
              location.reload();
              return;
            }
            if (phase==="compact") {
              check(dialog.open && !dialog.dataset.layout && !conversations.hidden && question.value==="Short" &&
                    expand.getAttribute("aria-label")==="Maximize AI Assistant",
                    "reload also restores the side panel with its history open");
              dialog.querySelector("[data-query-close]").click();
              history.replaceState({...history.state, proofPhase:"minimized"}, "");
              location.reload();
              return;
            }
            check(!dialog.open && !restoreRequests.length, "reload leaves a minimized assistant closed");
            document.body.dataset.outcome = "pass";
          } catch (error) { document.body.dataset.outcome = error.message; }
        }, 30);
        """
        self.run_controls((), harness, query_launcher_markup(), reduced_motion=True)

    def test_inset_control_focus_uses_the_label_instead_of_an_inner_border(self):
        harness = """
        setTimeout(()=>{try {
          const controls=document.querySelectorAll(".inv-review-controls select, .inv-inset-label input");
          if (controls.length!==2) throw Error("fixture covers the preview selector and shared input");
          for (const control of controls) {
            const wrapper=control.closest("label"), label=wrapper.querySelector("span");
            const border=getComputedStyle(wrapper).borderTopColor;
            control.focus();
            const style=getComputedStyle(control);
            if (document.activeElement!==control || style.outlineStyle!=="none" || style.borderTopWidth!=="0px" ||
                style.boxShadow!=="none" || getComputedStyle(wrapper).borderTopColor!==border ||
                getComputedStyle(label).textDecorationLine!=="underline") {
              throw Error(`${control.tagName} focused=${document.activeElement===control}, outline=${style.outlineStyle}, `+
                `border=${style.borderTopWidth}, shadow=${style.boxShadow}, outer=${getComputedStyle(wrapper).borderTopColor}, `+
                `expected outer=${border}, label=${getComputedStyle(label).textDecorationLine}`);
            }
            control.blur();
            if (getComputedStyle(label).textDecorationLine!=="none") throw Error("the label only indicates active focus");
          }
          document.body.dataset.outcome="pass";
        } catch (error) { document.body.dataset.outcome=error.message; }},20);
        """
        self.run_controls((), harness, """
          <div class="inv-console">
            <div class="inv-review-controls"><label><span>Overlay</span><select><option>Recognized text</option></select></label></div>
            <label class="inv-inset-label"><span>Template name</span><input value="Billing"></label>
          </div>
        """)

    def test_vision_settings_require_confirmation_to_enable_gemini(self):
        source = (APP / "pages/p00010-settings.apx").read_text(encoding="utf8")
        self.assertRegex(source, r"(?m)^\s*label: Save$")
        script = re.search(r"```javascript\n(.*?)\n\s*```", source, re.S)[1]
        setup = """
        const proxy = "google.gemini-2.5-flash", hosted = "cohere.test-vision", other = "xai.test-vision";
        let saved, success = 0;
        window.apex = {server:{process:async (name, args) => {
          if (name === "READ_VISION_SETTINGS") {
            return {enabled:"N", model:proxy, models:[{id:proxy,access:"PROXY"},
              {id:hosted,access:"HOSTED"},{id:other,access:"PROXY"}]};
          }
          saved=args;
          return {saved:true};
        }}, message:{showPageSuccess:() => success++}};
        """
        checks = """
        setTimeout(async () => {
          try {
            const model=document.querySelector("#inv-vision-model");
            const enabled=document.querySelector("#inv-vision-enabled");
            const check=(condition, message)=>{if(!condition) throw Error(message);};
            const save = document.querySelector(".inv-vision-save");
            check(model.value===proxy && !enabled.disabled && !enabled.checked,"restore selectable Gemini preference");
            check([...model.options].map(option=>option.textContent).join("|")===`Choose a model|${proxy}|${hosted}|${other}`,"model labels use model names only");
            const dialog=document.querySelector(".inv-vision-settings dialog");
            const label=model.closest("label");
            check(label.querySelector("span").textContent==="Vision model" &&
                getComputedStyle(label).borderTopStyle==="solid" && getComputedStyle(model).borderTopWidth==="0px",
                "model uses the shared inset field label");
            check(!document.querySelector(".inv-vision-settings").textContent.includes("OCI region"),"remove region and date");
            const choose=value=>{model.value=value;model.dispatchEvent(new Event("change"));};
            choose("");
            enabled.click();
            save.click();
            check(!dialog.open && !saved && !enabled.disabled && enabled.checked,"require a model at Save, keeping the checkbox usable");
            choose(other);
            save.click();
            check(!dialog.open && !saved && enabled.checked,"unsupported models cannot enable inference");
            choose(proxy);
            save.click();
            check(dialog.open && dialog.textContent.includes("Google") && !saved,"confirm Google processing before saving");
            dialog.querySelector("[data-cancel]").click();
            check(!dialog.open && !saved && enabled.checked,"cancel leaves the choice unsaved");
            save.click();
            dialog.querySelector("[data-confirm]").click();
            await new Promise(r => setTimeout(r, 0));
            check(saved.x01==="Y" && saved.x02===proxy && saved.x03==="Y" && success===1,"save confirmation");
            check(!document.querySelector("#inv-vision-status").textContent,"no regional notice when selecting the model");
            enabled.click();
            save.click();
            check(dialog.open && success===1,"disabling fallback also requires confirmation");
            dialog.querySelector("[data-confirm]").click();
            await new Promise(r => setTimeout(r, 0));
            check(saved.x01==="N" && saved.x02===proxy && saved.x03==="" && success===2,"save Gemini preference with inference off");
            document.body.dataset.outcome="pass";
          } catch(e) {document.body.dataset.outcome=e.message;}
        }, 10);
        """
        self.run_controls(("00010",), setup + script + checks, '<button class="inv-vision-save">Save</button>')

    def test_template_round_trip_and_external_batch_pagination(self):
        list_page = (APP / "pages/p00004-plantillas.apx").read_text(encoding="utf8")
        self.assertRegex(list_page, r"(?s)button add_template.*?hot: true.*?redirectThisApp.*?page: 11")
        self.assertRegex(list_page, r"(?s)button import_template.*?hot: true")
        self.assertNotIn('id="inv-template-detail"', list_page)
        editor_page = (APP / "pages/p00011-template-fields.apx").read_text(encoding="utf8")
        editor_css = editor_page.split("```css", 1)[1].split("```", 1)[0]

        harness = """
        const check = (test, text) => { if (!test) throw Error(text); };
        const nextTick = () => new Promise(r => setTimeout(r, 10));
        const list = document.getElementById("invoice-editor");
        const editor = document.getElementById("invoice-field-editor");
        const zip = document.getElementById("invoice-monitor");
        const dom = selector => document.querySelector(selector);
        let saved, downloaded, redirected, selected, resolveSave, removed, pages = [];
        const creates = [];
        const templates = [{id:"1", name:catalog.name, prefix:"source/billing/", count:12, editUrl:"?p11_template=1&cs=fixture"}];
        window.apex = {navigation:{redirect:url=>{redirected=url;}}, server:{process:async (name, data) => {
          if (name === "ABRIR") {
            if (data.x01 === "1") return {definition:JSON.stringify({...catalog, version:3})};
            return {templates:removed ? [] : templates,createUrl:"?page=11"};
          }
          if (name === "DELETE_TEMPLATE") { removed=data.x01; return {removed:true}; }
          if (name === "GUARDAR") {
            creates.push(data.x01);
            saved=JSON.parse(data.f01.join(""));
            if (creates.length===1) await new Promise(resolve=>{resolveSave=resolve;});
            return {id:"2",editUrl:"?p11_template=2&cs=fixture"};
          }
          if (name === "RECIENTES") return {batches:[{BATCH_ID:27,OBJECT_KEY:"entrada/externo.zip"}]};
          if (name === "ESTADO") {
            if (data.x01) selected=data.x01;
            if (!selected) return {};
            const offset=Number(data.x02); pages.push(offset);
            return {tracking:"entrada/externo.zip",items:[{BATCH_ID:27,STATE:"DONE",PROCESSED_DOCS:21,ETA_SECONDS:0}],
                    documentCount:21,documents:[{MEMBER_NAME:"documento-"+offset,STATE:"DONE"}]};
          }
          throw Error(name);
        }}};
        HTMLAnchorElement.prototype.click=function() {downloaded=this.href;};
        (async()=>{
          await InvoiceEditor.start(); InvoiceMonitor.start();
          const existing=dom("#inv-template-list tr");
          const edit=existing.querySelector('a[aria-label^="Edit fields"]');
          check(edit.getAttribute("href")==="?p11_template=1&cs=fixture" && edit.querySelector("svg") &&
                !existing.querySelector('a[aria-label^="View fields"]') && !list.querySelector("#inv-template-detail"),
                "the pencil points to the separate editor");
          existing.querySelector('button[aria-label^="Download JSON"]').click(); await nextTick();
          const exported=await (await fetch(downloaded)).json();
          check(exported.name===catalog.name && !Object.hasOwn(exported,"version"),"download saved template");
          const trash=existing.querySelector('button[aria-label^="Delete template"]');
          const confirmDelete=dom("#inv-template-delete");
          check(trash===existing.querySelector("td:last-child").lastElementChild, "template delete is the rightmost action");
          trash.click();
          check(confirmDelete.open && confirmDelete.textContent.includes(catalog.name) &&
                confirmDelete.querySelector("[data-confirm]").textContent === "Delete", "confirm the selected template with Delete");
          confirmDelete.querySelector("[data-cancel]").click();
          check(!confirmDelete.open && !removed,"cancel leaves the template active");
          trash.click();
          confirmDelete.querySelector("[data-confirm]").click();
          await nextTick();
          check(removed==="1" && !confirmDelete.open && list.textContent.includes("No templates have been saved."),
                "confirmed deletion reloads the list");
          const transfer=new DataTransfer();
          transfer.items.add(new File([JSON.stringify({...catalog,name:"Imported catalog",version:9})],"plantilla.json",{type:"application/json"}));
          const input=dom("#inv-json-file"); input.files=transfer.files; input.dispatchEvent(new Event("change"));
          for(let i=0; i<100 && !redirected; i++) await nextTick();
          check(redirected?.startsWith("?page=11#import="),"import navigates with one-time draft");
          const hash=new URL(redirected, location.href).hash;
          const key="invoice-template-import:"+new URLSearchParams(hash.slice(1)).get("import");
          history.replaceState(null, "", hash);
          list.remove();
          await InvoiceEditor.start();
          const groups=()=>editor.querySelectorAll("#inv-fields details[data-field]");
          const label=()=>groups()[0].querySelector("input");
          check(!dom("#inv-template-detail").hidden && dom("#inv-name").value==="Imported catalog" &&
                document.activeElement===dom("#inv-name") && groups().length===12 && !sessionStorage.getItem(key),
                "import draft populates the separate editor once");
          const fieldAction=(index,selector)=>groups()[index].parentElement.querySelector(selector);
          const editIcon=fieldAction(1,".inv-field-edit"), saveIcon=fieldAction(0,".inv-field-save");
          check(editIcon.querySelector('svg[aria-hidden="true"]') && saveIcon.querySelector('svg[aria-hidden="true"]') &&
                !editIcon.textContent.trim() && !saveIcon.textContent.trim() &&
                editIcon.getAttribute("aria-label")==="Edit field 2" &&
                saveIcon.getAttribute("aria-label")==="Save template from field 1" &&
                getComputedStyle(fieldAction(0,".inv-field-edit")).display==="none" &&
                getComputedStyle(fieldAction(1,".inv-field-save")).display==="none",
                "field edit and save use named SVG buttons in their respective states");
          check(groups()[0].open && !groups()[1].open && groups()[0].querySelectorAll("label").length===6 &&
                groups()[0].querySelector("textarea").rows===3 && fieldAction(0,".inv-field-remove svg") &&
                groups()[0].querySelector(".inv-field-number").textContent==="#1",
                "each field has labeled form controls and a remove icon");
          const grid=groups()[0].querySelector(".inv-template-field-controls");
          const [descriptionBox, labelsBox]=[...grid.querySelectorAll("textarea")].map(control=>control.getBoundingClientRect());
          const typeBox=grid.querySelector("select").getBoundingClientRect();
          const keyBox=grid.querySelectorAll("input")[1].getBoundingClientRect();
          check(getComputedStyle(grid).gridTemplateColumns.split(" ").length===4 &&
                Math.abs(descriptionBox.right-keyBox.right)<1 && Math.abs(labelsBox.left-typeBox.left)<1 &&
                getComputedStyle(dom("#inv-fields")).overflowY==="auto" &&
                dom("#inv-fields").scrollHeight>dom("#inv-fields").clientHeight &&
                groups()[0].querySelector("textarea").getBoundingClientRect().height>=80,"wide form uses multiple columns and internal scrolling");
          const templateName=dom("#inv-name");
          check(getComputedStyle(editor).maxWidth==="none" &&
                dom("#inv-template-detail").getBoundingClientRect().width===editor.getBoundingClientRect().width &&
                templateName.closest("label").querySelector("span").textContent==="Template name" &&
                getComputedStyle(templateName).borderTopWidth==="0px", "template form fills the editor and keeps the label inside the control");
          editor.style.inlineSize="22rem";
          check(getComputedStyle(grid).gridTemplateColumns.split(" ").length===1 && grid.scrollWidth<=grid.clientWidth,
                "narrow forms stack without horizontal overflow");
          editor.style.inlineSize="";
          const toggle=dom("#inv-toggle-fields");
          toggle.click();
          check([...groups()].every(group=>group.open) && toggle.getAttribute("aria-expanded")==="true", "expand every field");
          toggle.click();
          check([...groups()].every(group=>!group.open), "collapse every field");
          const fieldList=dom("#inv-fields"), lastField=groups()[groups().length-1], lastSummary=lastField.querySelector("summary");
          const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
          const canAnimate=CSS.supports("selector(details::details-content)") && !reduced;
          const fieldTransitions=()=>fieldList.getAnimations({subtree:true})
            .filter(animation=>animation.transitionProperty==="grid-template-rows");
          check(getComputedStyle(fieldList).scrollBehavior===(reduced ? "auto" : "smooth"), "scroll follows the motion preference");
          fieldList.style.scrollBehavior="auto";
          fieldList.style.maxBlockSize="26rem";
          for (const animation of fieldTransitions()) animation.finish();
          fieldList.scrollTop=fieldList.scrollHeight;
          await nextTick();
          const beforeExpand=fieldList.scrollTop, pageTop=window.scrollY;
          lastSummary.click();
          const opening=fieldTransitions();
          check(Boolean(opening.length)===canAnimate, "opening respects the motion preference");
          for (const animation of opening) animation.finish();
          await nextTick();
          check(lastField.open && fieldList.scrollTop>beforeExpand && window.scrollY===pageTop &&
                lastField.getBoundingClientRect().bottom<=fieldList.getBoundingClientRect().bottom,
                "opening the last field reveals its form within the internal list");
          lastSummary.click();
          const closing=fieldTransitions();
          check(!lastField.open && Boolean(closing.length)===canAnimate, "closing respects the motion preference");
          for (const animation of closing) animation.finish();
          fieldList.style.maxBlockSize="";
          fieldList.style.scrollBehavior="";
          fieldAction(0,".inv-field-edit").click();
          fieldAction(1,".inv-field-edit").click();
          check(!groups()[0].open && groups()[1].open, "opening one field folds the other");
          dom("#inv-add").click();
          check(groups().length===13 && groups()[12].open && !groups()[1].open &&
                document.activeElement===groups()[12].querySelector("input"),"add focuses the expanded form");
          fieldAction(12,".inv-field-remove").click();
          const deleteField=dom("#inv-field-delete");
          check(deleteField.open && deleteField.querySelector("[data-field-name]").textContent==="New field" && groups().length===13,
                "the trash names the field and asks before altering the draft");
          deleteField.querySelector("[data-cancel]").click();
          check(!deleteField.open && groups().length===13 && groups()[12].open,"cancel keeps the field and its open panel");
          fieldAction(12,".inv-field-remove").click();
          deleteField.querySelector("[data-confirm]").click();
          check(!deleteField.open && groups().length===12 && !groups()[0].open && !creates.length,"delete removes only the draft field");
          fieldAction(0,".inv-field-edit").click();
          label().value="Campo editado"; label().dispatchEvent(new Event("input",{bubbles:true}));
          const description=groups()[0].querySelector("textarea");
          description.value="Identificador del emisor, en el encabezado";
          description.dispatchEvent(new Event("input",{bubbles:true}));
          check(groups()[0].querySelector("summary").textContent==="#1 Campo editado","summary retains number and reflects the label");
          fieldAction(0,".inv-field-save").click();
          check(dom(".inv-template-save").disabled, "field save locks the header save while pending");
          check(!Object.hasOwn(saved,"version") && saved.name==="Imported catalog" && creates[0]==="",
                "import creates a template without a previous version");
          check(saved.fields[0].definition==="Identificador del emisor, en el encabezado" &&
                saved.fields[1].definition===catalog.fields[1].definition,"save and preserve descriptions");
          label().value="Edición posterior"; label().dispatchEvent(new Event("input",{bubbles:true}));
          resolveSave(); await nextTick();
          check(label().value==="Edición posterior" && dom("#inv-message").textContent.includes("unsaved") &&
                location.search==="?p11_template=2&cs=fixture","save preserves edits made in flight");
          dom(".inv-template-save").click(); await nextTick();
          check(creates[1]==="2" && saved.fields[0].label==="Edición posterior" &&
                dom("#inv-message").textContent==="Template saved." && dom(".inv-template-save").disabled &&
                fieldAction(0,".inv-field-save").disabled,"save targets the returned version and disarms both save controls");
          const select=zip.querySelector(".inv-batch"); select.value="27"; select.dispatchEvent(new Event("change"));
          await nextTick(); check(selected==="27" && zip.querySelector(".inv-range").textContent==="1–20 of 21","external selection");
          zip.querySelector(".inv-next").click(); await nextTick();
          check(pages.includes(20) && zip.querySelector(".inv-results").textContent.includes("documento-20"),"next");
          zip.querySelector(".inv-prev").click(); await nextTick();
          check(zip.querySelector(".inv-range").textContent==="1–20 of 21","previous");
          document.body.dataset.outcome="pass";
        })().catch(e=>{document.body.dataset.outcome="failure: "+e.message;});
        """
        for reduced_motion in (False, True):
            with self.subTest(reduced_motion=reduced_motion):
                self.run_controls(("00004", "00011", "00007"), harness,
                                  f"<style>{editor_css}</style>"
                                  '<button class="inv-template-import">Import</button>'
                                  '<input type="hidden" id="P11_TEMPLATE"><button class="inv-template-save">Save</button>',
                                  reduced_motion=reduced_motion)

    def test_template_editor_loads_and_saves_the_requested_version(self):
        harness = """
        const editor=document.getElementById("invoice-field-editor");
        const region=document.createElement("div");
        region.className="t-Region";
        region.innerHTML='<h2 class="t-Region-title">Template fields</h2>';
        editor.before(region); region.append(editor);
        const detail=document.getElementById("inv-template-detail");
        const save=document.querySelector(".inv-template-save");
        const redirects=[];
        let resolveOpen, savedWith, failSave=false;
        window.apex = {navigation:{redirect:(...args)=>redirects.push(args)},server:{process:async (name, data)=>{
          if (name==="ABRIR" && data.x01==="39") {
            await new Promise(resolve=>{resolveOpen=resolve;});
            return {definition:JSON.stringify(catalog)};
          }
          if (name==="GUARDAR") {
            if (failSave) throw Error("Save failed in the fixture");
            savedWith=data.x01;
            return {id:"40",editUrl:"?p11_template=40"};
          }
          throw Error("unexpected template version");
        }}};
        (async()=>{
          const loading=InvoiceEditor.start();
          if (!detail.hidden || !save.disabled) throw Error("save disabled until template loads");
          resolveOpen(); await loading;
          const input=document.getElementById("inv-name");
          const changeName=value=>{input.value=value;input.dispatchEvent(new Event("input",{bubbles:true}));};
          if (detail.hidden || !save.disabled || input.value!==catalog.name)
              throw Error("load the requested template with Save disabled");
          changeName("Billing edit");
          if (save.disabled) throw Error("a changed name enables Save");
          changeName(catalog.name);
          if (!save.disabled) throw Error("restoring the original name disables Save");
          changeName("Billing saved");
          save.click();
          await new Promise(resolve=>setTimeout(resolve,10));
          if (savedWith!=="39" || location.search!=="?p11_template=40" || !save.disabled)
              throw Error("save did not send the version originally loaded");
          const back=region.querySelector('a[aria-label="Back to Templates"]');
          const dialog=document.getElementById("inv-template-leave");
          back.click();
          if (dialog.open || redirects.length!==1 || redirects[0][0]!==back.href || redirects[0][1]!==true)
              throw Error("a clean editor returns directly to Templates");
          changeName("Billing draft");
          back.click();
          if (!dialog.open || redirects.length!==1) throw Error("the editor confirms before discarding a draft");
          dialog.querySelector("[data-cancel]").click();
          if (dialog.open || input.value!=="Billing draft" || redirects.length!==1)
              throw Error("cancel preserves the draft and stays in the editor");
          back.click(); dialog.querySelector("[data-discard]").click();
          if (dialog.open || redirects.length!==2 || redirects[1][0]!==back.href || redirects[1][1]!==true ||
              !window.dispatchEvent(new Event("beforeunload",{cancelable:true})))
              throw Error("confirmed discard returns without a second warning");
          changeName("Billing to save before leaving");
          failSave=true;
          back.click(); dialog.querySelector("[data-save]").click();
          await new Promise(resolve=>setTimeout(resolve,10));
          if (redirects.length!==2 || save.disabled || !document.getElementById("inv-message").textContent.includes("Save failed"))
              throw Error("a failed Save keeps the draft in the editor");
          failSave=false;
          back.click(); dialog.querySelector("[data-save]").click();
          await new Promise(resolve=>setTimeout(resolve,10));
          if (redirects.length!==3 || redirects[2][0]!==back.href || savedWith!=="40" || !save.disabled)
              throw Error("Save from the confirmation saves the selected version before returning");
          document.body.dataset.outcome="pass";
        })().catch(e=>{document.body.dataset.outcome="failure: "+e.message;});
        """
        self.run_controls(("00011",), harness,
                          '<input type="hidden" id="P11_TEMPLATE" value="39"><button class="inv-template-save">Save</button>')

    def test_pdf_fields_and_ocr_lines_have_separate_clickable_layers(self):
        harness = """
        const data = {tracking:"fixture", templateName:"Invoice Catalog", preview:"#original", items:[{STATE:"DONE",STAGE:"DONE",TEMPLATE_NAME:"Previous catalog"}],
          pages:[{PAGE_NO:1,WIDTH_PX:1200,HEIGHT_PX:900,IMAGE_URL:"data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7",METHOD:"native",FRAGMENT_TOTAL:2,FRAGMENT_SHOWN:2}],
          fields:[{FIELD_KEY:"invoice",LABEL:"Factura",STATUS:"found",NORMALIZED_TEXT:"DEMO",ANCHOR_TEXT:"Raw OCR excerpt",PAGE_NO:1,EVIDENCE_BOX:[.84,.005,.98,.03]},
                  {FIELD_KEY:"missing",LABEL:"Issue date",STATUS:"absent"}],
          lines:[{PAGE_NO:1,FRAGMENT_NO:1,TEXT_VALUE:"Otro texto",EVIDENCE_BOX:"[0.1,0.5,0.2,0.6]"},
                 {PAGE_NO:1,FRAGMENT_NO:2,TEXT_VALUE:"Otra región",EVIDENCE_BOX:"[0.3,0.5,0.4,0.6]"}]};
        for(let i=0;i<30;i++) data.fields.push({FIELD_KEY:"fixture-"+i,LABEL:"Field "+i,NORMALIZED_TEXT:"Value"});
        let notifyUpload, uploadCount=0, tracked;
        const awaitUpload=()=>new Promise(resolve=>{notifyUpload=resolve;});
        // Chromium's virtual-time budget can expire while a native FileReader task is pending.
        window.FileReader=class {
          readAsDataURL(blob) {
            const url=URL.createObjectURL(blob);
            try {
              const request=new XMLHttpRequest();
              request.open("GET",url,false);
              request.send();
              this.result="data:application/pdf;base64,"+btoa(request.responseText);
              this.onload();
            } finally { URL.revokeObjectURL(url); }
          }
        };
        window.apex={
          server:{chunk:text=>text.match(/.{1,8000}/g),process:(name,args,options)=>{
            if(name==="PROBAR") {
              uploadCount++;
              return new Promise((resolve,reject)=>{notifyUpload({args,options,resolve,reject});});
            }
            if(args.x01) tracked=args.x01;
            return Promise.resolve(data);
          }},
          item:id=>({setValue:value=>{document.getElementById(id).value=value;}})
        };
        InvoiceMonitor.start();
        setTimeout(()=>{
          try {
            const toolbar=document.querySelector(".inv-page-controls"), spread=document.querySelector(".inv-split");
            const docTitle=spread.querySelector("#inv-documento"), fieldsTitle=spread.querySelector("#inv-campos");
            const templateTitle=document.querySelector(".inv-template-heading");
            const filter=spread.querySelector(".inv-field-filter");
            const fieldName=spread.querySelector(".inv-field-name");
            if(templateTitle.hidden || templateTitle.textContent!=="Previous catalog" || !templateTitle.nextElementSibling.matches(".inv-timeline"))
              throw Error("the template used for this extraction appears above the timeline");
            const rem=getComputedStyle(document.documentElement).fontSize;
            if([templateTitle,docTitle,fieldsTitle].some(title=>getComputedStyle(title).fontSize!==rem || getComputedStyle(title).fontWeight!=="650"))
              throw Error("review headings match the region heading typography");
            if(toolbar.closest("section")!==spread.firstElementChild || toolbar.previousElementSibling!==docTitle) throw Error("document title above controls");
            if(Math.abs(docTitle.getBoundingClientRect().top-fieldsTitle.getBoundingClientRect().top)>1) throw Error("matching panel headers");
            if(filter.disabled || filter.getBoundingClientRect().top<=fieldsTitle.getBoundingClientRect().bottom) throw Error("filter below title");
            if(fieldsTitle.textContent!=="Extracted fields (32/1)") throw Error("total and found in heading");
            if(document.querySelector(".inv-open-original")) throw Error("duplicate PDF action");
            const status=document.querySelector(".inv-status");
            if(getComputedStyle(status).position!=="absolute") throw Error("completed status shouldn't occupy a row");
            const image=spread.querySelector("img"), panel=spread.firstElementChild.getBoundingClientRect();
            const documentLoader=spread.querySelector(".inv-document-loader");
            if(documentLoader.dataset.state!=="ready" || image.closest(".inv-preview").inert) throw Error("loaded evidence is revealed");
            if(getComputedStyle(spread).borderTopWidth!=="1px" || parseFloat(getComputedStyle(spread).borderTopLeftRadius)<=0)
              throw Error("the two review panes share a rounded border");
            const page=image.getBoundingClientRect(), resultsPanel=spread.lastElementChild.getBoundingClientRect();
            const resultsArea=spread.querySelector(".inv-results");
            const [found, missing]=resultsArea.querySelectorAll(".inv-match");
            if(Math.abs(found.getBoundingClientRect().width-resultsArea.clientWidth)>1 ||
               Math.abs(missing.getBoundingClientRect().left-resultsArea.getBoundingClientRect().left)>1) throw Error("full-width result rows");
            const foundTag=found.querySelector(".inv-field-status"), missingTag=missing.querySelector(".inv-field-status");
            if(fieldName.disabled || fieldName.options[1].text!=="Factura" ||
               fieldName.getBoundingClientRect().left>=filter.getBoundingClientRect().left) throw Error("field selector at the left");
            if(Math.abs(found.querySelector("h3").offsetHeight-missing.querySelector("h3").offsetHeight)>1) throw Error("even field title sizing");
            if(document.querySelector(".inv-refresh")) throw Error("no PDF refresh button");
            if(foundTag?.textContent!=="Found" || missingTag?.textContent!=="Missing") throw Error("field status tags");
            if(getComputedStyle(foundTag).backgroundColor===getComputedStyle(missingTag).backgroundColor) throw Error("status colors");
            if(getComputedStyle(missing).backgroundColor==="rgba(0, 0, 0, 0)" ||
               getComputedStyle(missing).backgroundColor===getComputedStyle(found).backgroundColor) throw Error("missing row has its own fill");
            if(missingTag.getBoundingClientRect().left<=missing.querySelector("h3").getBoundingClientRect().right) throw Error("status aligned to the right");
            if(missing.querySelector("strong, small, p") || found.querySelector("p") || found.textContent.includes("Raw OCR excerpt"))
              throw Error("redundant field text");
            const valueStyle=getComputedStyle(found.querySelector("strong"));
            if(Math.abs(parseFloat(valueStyle.fontSize) - parseFloat(rem)*.9)>.01 ||
               valueStyle.fontWeight!=="400" || valueStyle.color!=="rgb(0, 0, 0)") throw Error("plain black field values");
            const previewArea=documentLoader.querySelector(".inv-preview");
            if(Math.abs(page.width-previewArea.clientWidth)>1 || getComputedStyle(previewArea).overflowY!=="auto")
              throw Error("the document fits its own scroll pane");
            const docHeader=docTitle.closest("header").getBoundingClientRect().top;
            if(previewArea.scrollHeight>previewArea.clientHeight) {
              previewArea.scrollTop=50;
              if(previewArea.scrollTop<=0 || Math.abs(docTitle.closest("header").getBoundingClientRect().top-docHeader)>1)
                throw Error("the document scrolls below the fixed controls");
              previewArea.scrollTop=0;
            }
            if(getComputedStyle(image.parentElement).boxShadow!=="none") throw Error("document shadow");
            if(Math.abs(resultsPanel.height-panel.height)>1 || resultsArea.scrollHeight<=resultsArea.clientHeight) throw Error("results contained by document height");
            resultsArea.scrollTop=100;
            if(resultsArea.scrollTop!==100) throw Error("results scroll independently");
            resultsArea.scrollTop=0;
            const mask=spread.querySelector(".inv-evidence-mask");
            found.dispatchEvent(new PointerEvent("pointerenter",{pointerType:"mouse"}));
            if(!mask.classList.contains("is-active") || getComputedStyle(mask).clipPath==="none" ||
               getComputedStyle(mask).pointerEvents!=="none" || !spread.querySelector(".inv-box.is-spotlit")) throw Error("hover spotlights the PDF");
            if(!matchMedia("(prefers-reduced-motion: reduce)").matches && getComputedStyle(mask).transitionProperty!=="opacity") throw Error("spotlight cross-fade");
            found.dispatchEvent(new PointerEvent("pointerleave",{pointerType:"mouse"}));
            if(mask.classList.contains("is-active")) throw Error("hover spotlight removed when leaving");
            const field=document.querySelector(".inv-match button"); field.click();
            if(getComputedStyle(field).textDecorationLine!=="none") throw Error("field title not underlined");
            const mark=document.querySelector(".inv-box");
            if(document.activeElement!==mark || mark.getAttribute("aria-pressed")!=="true") throw Error("field to box");
            const caption=spread.querySelector(".inv-spot-label");
            const bounds=mark.parentElement.getBoundingClientRect();
            const label=caption.getBoundingClientRect();
            const style=getComputedStyle(mark);
            if(caption.hidden || caption.textContent!=="1. Factura" ||
               label.left<bounds.left || label.right>bounds.right ||
               label.top<=mark.getBoundingClientRect().bottom) throw Error("top-right caption fits below evidence");
            if(style.borderTopColor!=="rgba(0, 0, 0, 0)" || style.backgroundColor!=="rgba(0, 0, 0, 0)" ||
               style.outlineStyle!=="solid") throw Error("one outline around untinted evidence");
            mark.click(); if(document.activeElement!==field) throw Error("box to field");
            const cleared=()=>!mask.classList.contains("is-active") && caption.hidden &&
              !found.classList.contains("is-selected") && mark.getAttribute("aria-pressed")==="false" &&
              field.getAttribute("aria-pressed")==="false";
            document.body.click();
            if(!cleared()) throw Error("clicking outside the sheet clears the active evidence");
            field.click(); image.click();
            if(!cleared()) throw Error("clicking the unmarked sheet clears the active evidence");
            field.click(); mark.dispatchEvent(new KeyboardEvent("keydown", {bubbles:true,key:"Escape"}));
            if(!cleared() || document.activeElement!==mark) throw Error("Escape clears the active evidence and retains focus");
            const pick=status=>{filter.value=status; filter.dispatchEvent(new Event("change"));};
            pick("absent");
            if(spread.querySelector("img")!==image || documentLoader.dataset.state!=="ready") throw Error("filter changes keep the loaded document");
            if(resultsArea.querySelectorAll(".inv-match").length!==1 || !resultsArea.textContent.includes("Issue date") ||
               spread.querySelector(".inv-box")) throw Error("filter missing fields and marks");
            if(fieldsTitle.textContent!=="Extracted fields (32/1)") throw Error("count unaffected by filters");
            pick("ambiguous");
            if(!resultsArea.textContent.includes("No fields match these filters.")) throw Error("empty status filter");
            pick("absent");
            const layer=document.querySelectorAll(".inv-page-controls select")[1];
            layer.value="ocr"; layer.dispatchEvent(new Event("change"));
            const only=document.querySelectorAll(".inv-box");
            const results=document.querySelector(".inv-results").textContent;
            if(only.length!==2 || only[0].dataset.key!=="line-1" || !results.includes("Otro texto") || !results.includes("PDF text") || resultsArea.querySelector(".inv-field-status")) throw Error("native text layer");
            if(fieldsTitle.textContent!=="Recognized text (2)" || spread.querySelector(".inv-ocr-summary")) throw Error("recognized count only in heading");
            const region=spread.querySelector(".inv-region-filter");
            if(region.options[2].text!=="Text region 2" || region.closest(".inv-region-controls").hidden) throw Error("region choices shown");
            region.value="line-2"; region.dispatchEvent(new Event("change"));
            if(resultsArea.querySelectorAll(".inv-match").length!==1 || !resultsArea.textContent.includes("Otra región") ||
               spread.querySelectorAll(".inv-box").length!==1 || !spread.querySelector(".inv-box[data-key='line-2']")) throw Error("filter recognized region");
            if(!filter.closest(".inv-field-controls").hidden) throw Error("field filter hidden in recognized text");
            layer.value="fields"; layer.dispatchEvent(new Event("change"));
            if(!region.closest(".inv-region-controls").hidden) throw Error("region filter hidden in template fields");
            if(filter.value!=="absent" || resultsArea.querySelectorAll(".inv-match").length!==1) throw Error("restore status filter after overlay switch");
            pick("found");
            if(resultsArea.querySelectorAll(".inv-match").length!==1 || !spread.querySelector(".inv-box[data-key='invoice']")) throw Error("filter found and keep mark");
            fieldName.value="missing"; fieldName.dispatchEvent(new Event("change"));
            if(resultsArea.querySelector(".inv-match")) throw Error("combined field and status without matches");
            pick("");
            if(resultsArea.querySelectorAll(".inv-match").length!==1 || !resultsArea.textContent.includes("Issue date")) throw Error("filter by field");
            fieldName.value=""; fieldName.dispatchEvent(new Event("change"));
            if(resultsArea.querySelectorAll(".inv-match").length!==data.fields.length) throw Error("reset status filter");
            const file=document.createElement("input"); file.type="file"; file.id=file.name="P6_FILE";
            document.querySelector(".t-Region-bodyWrap").append(file);
            const run=document.querySelector(".inv-pdf-run");
            const back=document.querySelector(".inv-pdf-back");
            if(!run.hidden || back.hidden || back.nextElementSibling.textContent!=="Direct Processing") throw Error("completed result uses the back arrow beside the title");
            back.click();
            document.querySelector("#inv-pdf-exit [data-accept]").click();
            if(!run.disabled) throw Error("empty form disables extraction");
            if(!templateTitle.hidden) throw Error("a new execution clears the previous template heading");
            const upload=new DataTransfer(); upload.items.add(new File(["%PDF-1.4"],"synthetic.pdf",{type:"application/pdf"}));
            file.files=upload.files; file.dispatchEvent(new Event("change"));
            const preview=documentLoader.querySelector(".inv-preview");
            if(preview.querySelector("iframe, img") || !layer.disabled ||
               getComputedStyle(spread).display!=="none") throw Error("preview stays hidden until submit");
            if(!status.textContent.includes("Ready to extract: synthetic.pdf")) throw Error("selection feedback");
            if(!run.disabled || getComputedStyle(spread).display!=="none") throw Error("a PDF alone cannot start extraction");
            const template=document.getElementById("P6_ROUTE");
            template.value="source/invoice-catalog/";
            template.dispatchEvent(new Event("change"));
            if(run.disabled) throw Error("selecting a template enables extraction for a valid PDF");
            const invalid=new DataTransfer(); invalid.items.add(new File(["invalid"],"invalid.txt"));
            file.files=invalid.files; file.dispatchEvent(new Event("change"));
            if(!status.classList.contains("is-error") || getComputedStyle(status).position==="absolute") throw Error("file errors are visible");
            if(!run.disabled) throw Error("invalid file disables extraction");
            file.value=""; file.dispatchEvent(new Event("change"));
            setTimeout(async()=>{
              try {
                if(getComputedStyle(spread).display!=="none" || resultsArea.querySelector(".inv-match")) throw Error("removing a file keeps past results hidden");
                file.files=upload.files; file.dispatchEvent(new Event("change"));
                if(run.disabled || getComputedStyle(spread).display!=="none") throw Error("review waits for extraction");
                const request=awaitUpload();
                run.click();
                if(!run.disabled || getComputedStyle(run,"::before").animationName!=="inv-pdf-spin") throw Error("inline spinner and blocked action on submit");
                if(getComputedStyle(document.querySelector(".t-Region-bodyWrap")).display!=="none") throw Error("upload form is hidden during submit");
                const first=await request;
                if(first.args.pageItems || Object.hasOwn(first.args,"x03") || first.args.x04!=="synthetic.pdf" || first.args.x06!==template.value ||
                   atob(first.args.f01.join(""))!=="%PDF-1.4" || !(first.options.timeout>0)) throw Error("Ajax upload sends file bytes without setting session state");
                if(resultsArea.closest(".t-skel").dataset.state!=="loading" || !resultsArea.inert) throw Error("upload shows the placeholder");
                if(documentLoader.dataset.state!=="loading" || !preview.inert || preview.querySelector("iframe, img"))
                  throw Error("document remains concealed while the upload is pending");
                if(!status.textContent.includes("Uploading the original PDF") || getComputedStyle(spread).display==="none" ||
                   document.querySelector('[aria-current="step"]').textContent!=="ReceivedIn progress") throw Error("submit immediately opens the live timeline");
                if(templateTitle.hidden || templateTitle.textContent!=="Invoice Catalog") throw Error("the current template appears during upload");
                const placeholder=documentLoader.querySelector(".inv-document-placeholder");
                const documentBounds=documentLoader.getBoundingClientRect(), placeholderBounds=placeholder.getBoundingClientRect();
                if(documentBounds.height<=0 || ["top","right","bottom","left"].some(edge=>Math.abs(documentBounds[edge]-placeholderBounds[edge])>1))
                  throw Error("document skeleton covers the full preview");
                if(placeholder.children[2].getBoundingClientRect().height<documentBounds.height/2)
                  throw Error("document skeleton shows rows through the preview");
                run.click();
                if(uploadCount!==1) throw Error("no duplicate upload while waiting for confirmation");
                first.reject(new Error("network error"));
                await new Promise(resolve=>setTimeout(resolve,0));
                if(run.disabled || !status.classList.contains("is-error") || getComputedStyle(spread).display!=="none") throw Error("failed upload restores the form and shows an error");
                const split=new DataTransfer();
                split.items.add(new File(["%PDF-1.4", new Uint8Array(384*1024)],"synthetic.pdf",{type:"application/pdf"}));
                file.files=split.files; file.dispatchEvent(new Event("change"));
                const opening=awaitUpload();
                run.click();
                const part=await opening;
                if(part.args.x02!=="0" || part.args.x05!=="N" || atob(part.args.f01.join("")).length!==384*1024)
                  throw Error("large PDF begins with a bounded part");
                const finishing=awaitUpload();
                part.resolve({received:true});
                const last=await finishing;
                if(last.args.x01!==part.args.x01 || last.args.x02!=="1" || last.args.x05!=="Y") throw Error("last part belongs to the same ordered upload");
                data.tracking="second-extraction";
                data.pages[0].IMAGE_URL+="#second-extraction";
                data.fields[0].NORMALIZED_TEXT="SECOND";
                last.resolve({tracking:data.tracking});
                await new Promise(resolve=>setTimeout(resolve,20));
                if(tracked!==data.tracking || file.value || !resultsArea.textContent.includes("SECOND") || resultsArea.inert)
                  throw Error("accepted upload is tracked and revealed on the same page");
                const secondImage=spread.querySelector(".inv-page-image img");
                if(secondImage===image || secondImage?.getAttribute("src")!==data.pages[0].IMAGE_URL)
                  throw Error("the same page number displays the new extraction's image");
                document.body.dataset.outcome="pass";
              } catch(e) { document.body.dataset.outcome=e.message; }
            },20);
          } catch(e) { document.body.dataset.outcome=e.message; }
        },20);
        """
        self.run_controls(("00006",), harness, """
            <form class="inv-pdf-input">
              <div class="t-Region-headerItems--title"><h2 class="t-Region-title">Direct Processing</h2></div>
              <button type="button" class="inv-pdf-run">Run extraction</button>
              <div class="t-Region-bodyWrap"><select id="P6_ROUTE" required>
                <option value="">Choose a template</option><option value="source/invoice-catalog/">Invoice Catalog</option>
              </select></div>
            </form>
        """)

    def test_pdf_hover_scrolls_only_document_to_reveal_evidence(self):
        harness = """
        const field=(label,top)=>({FIELD_KEY:label,LABEL:label,STATUS:"found",PAGE_NO:1,
          EVIDENCE_BOX:[.2,top,.4,top+.025]});
        const image="data:image/svg+xml,"+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="2000"/>');
        const data={tracking:"fixture",items:[{STATE:"DONE",STAGE:"DONE",TEMPLATE_NAME:"Billing"}],
          pages:[{PAGE_NO:1,WIDTH_PX:640,HEIGHT_PX:2000,IMAGE_URL:image}],
          fields:[field("First evidence",.025),field("Last evidence",.86),
            ...Array.from({length:24},(_,i)=>({FIELD_KEY:"padding-"+i,LABEL:"Field "+i,STATUS:"absent"}))]};
        window.apex={server:{process:async()=>data}};
        InvoiceMonitor.start();
        setTimeout(()=>{
          try {
            const preview=document.querySelector(".inv-preview"), results=document.querySelector(".inv-results");
            const [first,last]=results.querySelectorAll(".inv-match");
            const mark=field=>preview.querySelector(`[data-key="${field}"]`);
            const visible=marker=>{
              const top=preview.getBoundingClientRect().top+preview.clientTop;
              const box=marker.getBoundingClientRect();
              return box.top>=top-1 && box.bottom<=top+preview.clientHeight+1;
            };
            const hover=(row,type="mouse")=>row.dispatchEvent(new PointerEvent("pointerenter",{pointerType:type}));
            const scrollTo=preview.scrollTo.bind(preview), requests=[];
            preview.scrollTo=options=>{requests.push(options);scrollTo({...options,behavior:"instant"});};
            const behavior=matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
            results.scrollTop=90;
            const listTop=results.scrollTop, outerTop=window.scrollY;
            if(preview.inert || !listTop || !visible(mark("First evidence")) || visible(mark("Last evidence")))
              throw Error("fixture has a scrolled results list and both visible and hidden evidence");
            hover(last,"touch");
            if(requests.length || preview.scrollTop) throw Error("touch does not scroll on pointerenter");
            hover(last);
            if(requests.at(-1)?.behavior!==behavior || !visible(mark("Last evidence")) || !preview.scrollTop)
              throw Error("hover reveals evidence below the viewport using the requested motion preference");
            const position=preview.scrollTop;
            hover(last);
            if(preview.scrollTop!==position) throw Error("visible evidence keeps the current document position");
            hover(first);
            if(requests.at(-1)?.behavior!==behavior || !visible(mark("First evidence")) || preview.scrollTop>=position)
              throw Error("hover reveals evidence above the viewport");
            if(results.scrollTop!==listTop || window.scrollY!==outerTop)
              throw Error("hover never moves the field list or page");
            document.body.dataset.outcome="pass";
          } catch(e) { document.body.dataset.outcome=e.message; }
        },20);
        """
        for reduced_motion in (False, True):
            with self.subTest(reduced_motion=reduced_motion):
                self.run_controls(("00006",), harness, reduced_motion=reduced_motion)

    def test_pdf_highlights_services_from_their_saved_cell_locations(self):
        harness = """
        const line = (FRAGMENT_NO, TEXT_VALUE, EVIDENCE_BOX, PAGE_NO=1) => ({FRAGMENT_NO, TEXT_VALUE, EVIDENCE_BOX, PAGE_NO});
        const service = (FIELD_KEY, ORIGINAL_TEXT) => ({FIELD_KEY, ORIGINAL_TEXT, LABEL:FIELD_KEY,
          STATUS:"found", METHOD:"native", PAGE_NO:1, EVIDENCE:"Servicio / " + ORIGINAL_TEXT.split("; ")[0]});
        const data = {tracking:"fixture", items:[{STATE:"DONE", STAGE:"DONE", TEMPLATE_NAME:"Billing"}],
          pages:[{PAGE_NO:1,WIDTH_PX:600,HEIGHT_PX:800,IMAGE_URL:"data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"}],
          fields:[service("Services", "Glucosa en suero; Radiografia de torax"), service("Ambiguous", "Repetido; Radiografia de torax")],
          lines:[line(1,"Glucosa en suero",[.23,.2,.51,.22]), line(2,"Radiografia de torax",[.23,.25,.58,.27]),
            line(3,"Repetido",[.23,.10,.38,.12]), line(4,"Repetido",[.23,.13,.38,.15]),
            line(5,"Glucosa en suero",[.23,.2,.51,.22],2)]};
        window.apex={server:{process:async()=>data}};
        InvoiceMonitor.start();
        setTimeout(()=>{
          try {
            const marker=document.querySelector('[data-key="Services"]');
            const [match,ambiguous]=document.querySelectorAll(".inv-match");
            const mask=document.querySelector(".inv-evidence-mask");
            if(!marker || marker.style.left!=="23%" || marker.style.top!=="20%" || !ambiguous || ambiguous.querySelector("button"))
              throw Error("service cells on the matching page yield one box only where the match is unique");
            if(Math.abs(parseFloat(marker.style.width)-35)>.01 || Math.abs(parseFloat(marker.style.height)-7)>.01)
              throw Error("the service box includes both table rows");
            match.dispatchEvent(new PointerEvent("pointerenter",{pointerType:"mouse"}));
            if(!mask.classList.contains("is-active") || !marker.classList.contains("is-spotlit")) throw Error("hover highlights the service evidence");
            match.dispatchEvent(new PointerEvent("pointerleave",{pointerType:"mouse"}));
            if(mask.classList.contains("is-active")) throw Error("leaving the service clears the hover highlight");
            document.body.dataset.outcome="pass";
          } catch(e) { document.body.dataset.outcome=e.message; }
        },20);
        """
        self.run_controls(("00006",), harness)

    def test_pdf_tracks_live_stages_and_resets_when_starting_a_new_execution(self):
        harness = """
        let row={STATE:"QUEUED", STAGE:"QUEUED"}, fields=[], nextPoll;
        window.apex={server:{process:async()=>({tracking:"fixture", preview:"#original", items:[row], fields})}};
        const schedule=window.setTimeout;
        window.setTimeout=(fn, ms)=>ms===1000 ? (nextPoll=fn, 0) : schedule(fn, ms);
        const run=document.querySelector(".inv-pdf-run");
        const form=document.querySelector(".t-Region-bodyWrap");
        const panel=document.querySelector(".inv-results").closest(".t-skel");
        const placeholder=panel.querySelector(".t-skel-skeleton");
        const results=panel.querySelector(".inv-results");
        const documentLoader=document.querySelector(".inv-document-loader");
        const preview=documentLoader.querySelector(".inv-preview");
        const check=(condition, message)=>{ if(!condition) throw Error(message); };
        const current=()=>document.querySelector('[aria-current="step"]');
        const documentPending=()=>documentLoader.dataset.state==="loading" &&
          documentLoader.getAttribute("aria-busy")==="true" && preview.inert && !preview.querySelector("iframe, img");
        InvoiceMonitor.start();
        (async()=>{
          await Promise.resolve();
          check(run.disabled && getComputedStyle(form).display==="none", "tracked job stays locked after reload");
          check(panel.dataset.state==="loading" && panel.getAttribute("aria-busy")==="true" && results.inert,
                "busy results are replaced by the placeholder");
          check(documentPending(), "reopening a queued job keeps the original PDF hidden");
          const lockedSelectors=[...document.querySelectorAll(".inv-page-controls select, .inv-field-controls select")];
          check(lockedSelectors.length===4 && lockedSelectors.every(select=>{
            const label=select.closest("label"), style=getComputedStyle(select);
            return select.disabled && style.color===getComputedStyle(label.querySelector("span")).color &&
              style.backgroundColor==="rgba(0, 0, 0, 0)" && style.opacity==="1";
          }), "each disabled control grays out its label and value together");
          check(placeholder.getAttribute("aria-hidden")==="true" && getComputedStyle(placeholder).visibility==="visible" && !results.textContent,
                "decorative skeleton is visible in place of waiting text");
          const reducedMotion=matchMedia("(prefers-reduced-motion: reduce)").matches;
          check(getComputedStyle(placeholder.firstElementChild).animationName===(reducedMotion ? "none" : "t-skel-pulse"), "respect motion preference");
          const received=current();
          await nextPoll();
          check(current()===received, "unchanged stage keeps its animation");
          check(panel.firstElementChild===placeholder, "polling does not recreate or restart the skeleton");
          for(const [stage, title] of [["READ_PDF","Read PDF"],["OCR","Optical recognition"],
                                       ["EXTRACT_FIELDS","Extract fields"],["LOCATE_EVIDENCE","Locate evidence"]]) {
            row={STATE:"RUNNING", STAGE:stage};
            await nextPoll();
            check(current().textContent===title+"In progress", "polling advances to "+title);
            check(documentPending(), "the document stays behind the skeleton during "+title);
            check(getComputedStyle(current()).animationName==="inv-pdf-progress", "active stage is animated");
            check(current().previousElementSibling.dataset.state==="Complete", "previous stage is complete");
          }
          row={STATE:"DONE", STAGE:"DONE"};
          fields=[{FIELD_KEY:"invoice", LABEL:"Invoice number", STATUS:"found", NORMALIZED_TEXT:"DEMO"},
                  {FIELD_KEY:"amount", LABEL:"Invoice total", STATUS:"found", METHOD:"genai", NORMALIZED_TEXT:"25000", PAGE_NO:1},
                  {FIELD_KEY:"reference", LABEL:"Reviewed reference", STATUS:"found", METHOD:"genai", NORMALIZED_TEXT:"OLD",
                   EFFECTIVE_VALUE:"QA-CORRECTED", REVIEW_STATE:"APROBADO", PAGE_NO:1}];
          await nextPoll();
          const vision=results.querySelector('.inv-field-status[data-status="review"]');
          check(vision?.textContent==="Needs review" && vision.closest("article").textContent.includes("Generative AI"),
                "a value recovered by vision is identified and requires review");
          const approved=results.querySelector('.inv-field-status[data-status="approved"]');
          check(approved?.textContent==="Approved" && approved.closest("article").textContent.includes("QA-CORRECTED"),
                "direct processing shows the reviewed value and status when reopened");
          check(current().textContent==="ResultComplete" && getComputedStyle(form).display==="none", "completed review keeps the form hidden");
          const back=document.querySelector(".inv-pdf-back");
          check(run.hidden && !back.hidden && back.getAttribute("aria-label")==="Back to new execution", "completion offers a back arrow");
          check(panel.dataset.state==="ready" && panel.getAttribute("aria-busy")==="false" && !results.inert && results.textContent.includes("DEMO"),
                "real results replace the busy state and become accessible");
          const frame=preview.querySelector("iframe");
          check(frame?.getAttribute("src")==="#original" && documentLoader.dataset.state==="loading" && preview.inert,
                "successful extraction without page images starts loading the original PDF");
          frame.dispatchEvent(new Event("load"));
          check(documentLoader.dataset.state==="ready" && !preview.inert, "the original PDF is revealed after loading");
          check(getComputedStyle(results).transitionDuration===(reducedMotion ? "0s" : "0.4s, 0.4s"), "reveal follows the motion preference");
          back.click();
          const exit=document.querySelector("#inv-pdf-exit");
          const cancel=exit.querySelector("[data-cancel]"), accept=exit.querySelector("[data-accept]");
          check(exit.open && exit.querySelector("h2").textContent==="Exit review view?" &&
                cancel.textContent==="Cancel" && accept.textContent==="Accept" && !back.hidden,
                "back asks in English before leaving the review");
          cancel.click();
          check(!exit.open && !back.hidden && preview.querySelector("iframe")===frame,
                "cancel keeps the open review and its document");
          back.click();
          accept.click();
          check(!exit.open, "accept closes the confirmation");
          check(back.hidden && !run.hidden && run.disabled && run.textContent==="Run extraction" && getComputedStyle(form).display!=="none", "new execution restores upload controls");
          check(getComputedStyle(document.querySelector(".inv-split")).display==="none" && !results.querySelector(".inv-match"), "previous review is hidden");
          check(document.activeElement.id==="P6_FILE", "focus returns to the PDF input");
          const transfer=new DataTransfer();
          transfer.items.add(new File(["%PDF-1.4"], "synthetic.pdf"));
          const upload=document.getElementById("P6_FILE");
          upload.files=transfer.files;
          upload.dispatchEvent(new Event("change"));
          const template=document.getElementById("P6_ROUTE");
          check(run.disabled && template.value==="", "a new execution requires selecting a template");
          template.value="source/qa/"; template.dispatchEvent(new Event("change"));
          check(!run.disabled, "a template and valid PDF enable extraction");
          template.value=""; template.dispatchEvent(new Event("change"));
          check(run.disabled, "clearing the template disables extraction again");
          template.value="source/qa/"; template.dispatchEvent(new Event("change"));
          form.querySelector(".a-FileDrop-remove").click();
          check(run.disabled, "APEX remove disables extraction even without a native change event");
          document.body.dataset.outcome="pass";
        })().catch(error=>{document.body.dataset.outcome=error.message;});
        """
        self.run_controls(("00006",), harness, """
            <section class="inv-pdf-input">
              <div class="t-Region-headerItems--title"><h2 class="t-Region-title">Direct Processing</h2></div>
              <button class="inv-pdf-run">Run extraction</button>
              <div class="t-Region-bodyWrap"><div id="P6_FILE_CONTAINER">
                <select id="P6_ROUTE" required><option value="">Choose a template</option><option value="source/qa/">QA</option></select>
                <input type="file" id="P6_FILE">
                <button type="button" class="a-FileDrop-remove">Remove</button>
              </div></div>
            </section>
        """)

    def test_pdf_retries_temporary_status_error_without_refresh(self):
        harness = """
        let calls=0;
        window.apex={server:{process:async()=>{
          if(++calls===1) throw Error("temporary");
          return {};
        }}};
        const schedule=window.setTimeout;
        window.setTimeout=(fn, ms)=>schedule(fn, ms===4000 ? 5 : ms);
        InvoiceMonitor.start();
        setTimeout(()=>{
          const status=document.querySelector(".inv-status");
          const review=document.querySelector(".inv-split");
          document.body.dataset.outcome=calls===2 && !status.classList.contains("is-error") &&
            getComputedStyle(review).display==="none" ? "pass" : "automatic status retry and empty review hidden";
        },40);
        """
        self.run_controls(("00006",), harness)

    def test_batch_and_direct_fields_share_numbered_dialog(self):
        page = (APP / "pages/p00002-documentos.apx").read_text(encoding="utf8")
        script = re.search(r"```javascript\n(.*?)\n\s*```", page, re.S)[1]
        styles = re.search(r"```css\n(.*?)\n\s*```", page, re.S)[1]
        dialogs = re.search(r"region dialogs \(.*?```html\n(.*?)\n\s*```", page, re.S)[1]

        for mode in ("batch", "direct"):
            with self.subTest(mode=mode):
                direct = mode == "direct"
                html = (dialogs.replace("&P2_BATCH!ATTR.", "" if direct else "7")
                        .replace("&P2_TEST!ATTR.", "evidence-2" if direct else "")
                        .replace("f?p=&APP_ID.:1:&APP_SESSION.", "#executions"))
                markup = f"<style>{styles}</style>{html}"
                if not direct:
                    eye = re.search(r"column DOCUMENT_ID \(.*?```html\n(.*?)\n\s*```", page, re.S)[1]
                    markup += (
                        '<div class="inv-batch-detail"><h2 class="t-Region-title">Batch 7 · Documents</h2>'
                        + eye.replace("#DOCUMENT_ID!ATTR#", "11").replace("#MEMBER_NAME!ATTR#", "sample.pdf")
                        + "</div>"
                    )
                harness = "const direct=" + json.dumps(direct) + ";\n" + """
                const calls = [];
                window.apex = {server: {process: async (name, params) => {
                    calls.push({name, params});
                    return {filename: direct ? "direct.pdf" : null, items: [
                        {LABEL: "Invoice number", EFFECTIVE_VALUE: "DEMO-7", PAGE_NO: 1,
                         METHOD: "native", REVIEW_STATE: "LEIDO", RESULT_ID: 25, REVISION: 0},
                        {LABEL: "Total", EFFECTIVE_VALUE: "300.00", METHOD: "genai",
                         REVIEW_STATE: "REVISAR", RESULT_ID: 26, REVISION: 0}
                    ]};
                }}};
                """ + script + """
                const check = (ok, message) => { if (!ok) throw Error(message); };
                (async () => {
                    const modal = document.querySelector("#inv-fields-dialog");
                    const heading = document.querySelector(direct ? "#inv-direct-heading h1" : ".t-Region-title");
                    check(heading.previousElementSibling.getAttribute("aria-label")==="Back to Monitoring",
                          "Back control is directly before the active heading");
                    check(modal.open===direct, "Direct opens the dialog on entry, Batch waits for an action");
                    if (!direct) {
                        const eye = document.querySelector("button[data-document]");
                        eye.addEventListener("click", event => event.stopPropagation());
                        eye.querySelector("svg").dispatchEvent(new MouseEvent("click", {bubbles:true}));
                    }
                    await Promise.resolve();
                    check(calls.length===1 && calls[0].name==="LOAD_DOCUMENT_FIELDS", "One fields request");
                    const request = calls[0].params;
                    check(direct ? request.x03==="evidence-2" : request.x01==="11" && request.x02==="7",
                          "Request identifies the right evidence");
                    check(modal.querySelector("h2").textContent===(direct ? "direct.pdf" : "sample.pdf"), "Loaded filename");
                    const rows = [...modal.querySelectorAll("tbody tr")];
                    check(modal.querySelector("th").textContent==="#" && rows.map(r=>r.cells[0].textContent).join(",")==="1,2",
                          "Numbered rows are first in both dialogs");
                    check(rows[0].cells[2].textContent==="DEMO-7" &&
                          rows[1].textContent.includes("Generative AI") && rows[1].textContent.includes("Needs review"),
                          "Extracted values and review states are visible");
                    check(modal.querySelector("[data-review-column]").hidden===direct &&
                          rows[0].querySelector("button")?.disabled!==true &&
                          Boolean(rows[0].querySelector("button"))!==direct,
                          "Only batch fields can open a correction");
                    const close = modal.querySelector("[data-dialog-close]");
                    const glyph = close.querySelector("svg");
                    const buttonRect = close.getBoundingClientRect(), glyphRect = glyph.getBoundingClientRect();
                    check(getComputedStyle(glyph).stroke==="rgb(41, 39, 36)" &&
                          Math.abs(buttonRect.x + buttonRect.width/2 - glyphRect.x - glyphRect.width/2) < 1 &&
                          Math.abs(buttonRect.y + buttonRect.height/2 - glyphRect.y - glyphRect.height/2) < 1,
                          "Close SVG is dark and centered on both axes");
                    if (!direct) {
                        rows[0].querySelector("button").click();
                        check(document.querySelector("#inv-review-dialog").open, "Batch correction remains available");
                    }
                    document.body.dataset.outcome = "pass";
                })().catch(error => { document.body.dataset.outcome = error.message; });
                """
                self.run_controls((), harness, markup)

    def run_controls(self, page_numbers, harness, markup="", *, reduced_motion=False):
        regions = []
        for number in page_numbers:
            source = next((APP / "pages").glob(f"p{number}-*.apx")).read_text(encoding="utf8")
            region = re.search(r"```html\n(.*?)\n[ \t]*```", source, re.S)[1]
            if number == "00006":
                css = re.search(r"```css\n(.*?)\n\s*```", source, re.S)[1]
                region = f'<style>{css}</style><div class="t-Region inv-pdf-review">{region}</div>'
            regions.append(region)
        code = "\n".join((FILES / filename).read_text(encoding="utf8") for filename in ("invoice-editor.js", "invoice-monitor.js", "invoice-assistant.js"))
        catalog = json.loads((ROOT / "source/invoice-catalog.json").read_text(encoding="utf8"))
        styles = (FILES / "invoice.css").read_text(encoding="utf8")
        html = "<!doctype html><meta charset=utf-8><style>" + styles + "</style><body>" + global_markup() + markup + "".join(regions)
        html += "<script>const catalog=" + json.dumps(catalog) + ";\n" + code + "\n" + harness + "</script>"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "controls.html"
            path.write_text(html, encoding="utf8")
            motion = ["--force-prefers-reduced-motion"] if reduced_motion else []
            run = subprocess.run([BROWSER, "--headless", "--disable-gpu", "--disable-background-networking", *motion,
                                  "--no-first-run", "--window-size=1447,1018", "--user-data-dir=" + str(Path(temp) / "profile"),
                                  "--dump-dom", "--virtual-time-budget=4000", path.as_uri()],
                                 capture_output=True, timeout=45)
            result = re.search(rb'<body data-outcome="([^"]+)"', run.stdout)
            self.assertEqual(result[1] if result else None, b"pass", result[1].decode() if result else None)
