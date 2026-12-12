/* global apex */
globalThis.InvoiceEditor = (() => {
    "use strict";
    const id = (name) => document.getElementById(name);
    const types = [["string", "Text"], ["date", "Date"], ["currency", "Amount"], ["year", "Year"]];
    const applicability = [["required", "Required"], ["optional", "Optional"], ["conditional", "Conditional"]];
    let draft, selectedId, savedSnapshot, modified = false, saving = false;
    const importKey = (token) => "invoice-template-import:" + token;

    function draftSnapshot() {
        const fields = draft.fields.map(field => [field.key, field.label, field.type, field.format || field.type,
            field.applicability, field.definition || "", field.labels, field.currency]);
        return JSON.stringify([id("inv-name").value.trim(), fields]);
    }

    function saveUnavailable() {
        return saving || !modified;
    }

    function syncSaveButtons() {
        for (const button of document.querySelectorAll(".inv-template-save, .inv-field-save, .inv-template-leave-save")) {
            button.disabled = saveUnavailable();
        }
    }

    function updateDraftState() {
        modified = draftSnapshot() !== savedSnapshot;
        syncSaveButtons();
    }

    function message(text, error = false) {
        id("inv-message").textContent = text;
        id("inv-message").classList.toggle("inv-error", error);
    }

    function boundedText(value, max) {
        return typeof value === "string" && !!value.trim() && value.length <= max;
    }

    function validFieldKind(field) {
        const formats = {string:["string","year"], date:["date"], currency:["currency"]};
        return Object.hasOwn(formats, field.type) && formats[field.type].includes(field.format || field.type)
            && (!field.currency || (field.type === "currency" && /^[A-Z]{3}$/.test(field.currency)));
    }

    function validField(field, keys) {
        if (!field || !boundedText(field.label, 200) || !boundedText(field.key, 64)) return false;
        if (!/^[a-z][a-z0-9_]*$/.test(field.key) || keys.has(field.key) || !validFieldKind(field)) return false;
        if (!["required", "optional", "conditional"].includes(field.applicability)) return false;
        if (field.definition !== undefined &&
            (typeof field.definition !== "string" || field.definition.length > 1000)) return false;
        return Array.isArray(field.labels) && field.labels.length > 0 && field.labels.length <= 25
            && field.labels.every(label => boundedText(label, 100));
    }

    function validate(value) {
        if (!value || !boundedText(value.name, 100) ||
            !Array.isArray(value.fields) ||
            !value.fields.length || value.fields.length > 100) {
            throw Error("Enter a name and 1 to 100 fields.");
        }
        delete value.version;
        const keys = new Set();
        value.fields.forEach((field, i) => {
            if (!validField(field, keys)) {
                throw Error("Check the key, label, matching text and type of field " + (i + 1) + ".");
            }
            keys.add(field.key);
        });
        if (new Blob([JSON.stringify(value)]).size > 250000) throw Error("The template exceeds 250 KB.");
        return value;
    }

    function element(tag, text) {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function iconAction(icon, label, url) {
        const action = element(url ? "a" : "button");
        if (url) action.href = url;
        else action.type = "button";
        action.className = "inv-template-icon";
        action.title = label;
        action.setAttribute("aria-label", label);
        action.append(id("inv-icon-" + icon).content.cloneNode(true));
        return action;
    }

    function updateType(field, type) {
        field.type = type === "year" ? "string" : type;
        if (type === "year") field.format = "year";
        else delete field.format;
        if (type !== "currency") delete field.currency;
    }

    function cell(row, text) {
        const td = element("td", text);
        row.append(td);
        return td;
    }

    function control(field, key, title, options) {
        const label = element("label", title);
        const multiline = key === "labels" || key === "definition";
        const input = element(options ? "select" : multiline ? "textarea" : "input");
        if (options) {
            options.forEach(([value, caption]) => input.add(new Option(caption, value)));
            input.value = key === "type" && field.format === "year" ? "year" : field[key];
        } else if (key === "labels") {
            input.rows = 3;
            input.maxLength = 2524;
            input.value = (field.labels || []).join("\n");
        } else if (key === "definition") {
            input.rows = 3;
            input.maxLength = 1000;
            input.value = field.definition || "";
        } else {
            input.maxLength = key === "label" ? 200 : 64;
            input.value = field[key] || "";
        }
        input.addEventListener(options ? "change" : "input", () => {
            if (key === "labels") field.labels = input.value.split(/\r?\n/).map(text => text.trim()).filter(Boolean);
            else if (key === "type") updateType(field, input.value);
            else if (key === "definition" && !input.value.trim()) delete field.definition;
            else field[key] = input.value;
            updateDraftState();
        });
        label.append(input);
        if (key !== "labels") return label;
        const wrapper = element("div");
        const help = element("small", "One printed label per line.");
        help.id = "inv-labels-help-" + draft.fields.indexOf(field);
        input.setAttribute("aria-describedby", help.id);
        wrapper.append(label, help);
        return wrapper;
    }

    function expandedFields() {
        return new Set(Array.from(id("inv-fields").querySelectorAll("details[open]"),
            group => draft.fields[group.dataset.field]));
    }

    function syncFieldToggle() {
        const list = id("inv-fields");
        const toggle = id("inv-toggle-fields");
        const hasFields = !!list.querySelector("details");
        const allOpen = hasFields && !list.querySelector("details:not([open])");
        const label = allOpen ? "Collapse all fields" : "Expand all fields";
        toggle.disabled = !hasFields;
        toggle.title = label;
        toggle.setAttribute("aria-label", label);
        toggle.setAttribute("aria-expanded", String(allOpen));
    }

    async function openOnly(group) {
        const list = id("inv-fields");
        for (const other of list.querySelectorAll("details[open]")) {
            if (other !== group) other.open = false;
        }
        group.open = true;
        const movement = list.getAnimations({subtree:true}).filter(animation => animation.transitionProperty === "grid-template-rows");
        if (movement.length) await Promise.allSettled(movement.map(animation => animation.finished));
        if (!group.isConnected || !group.open || list.querySelectorAll("details[open]").length !== 1) return;
        const top = list.getBoundingClientRect().top + list.clientTop;
        const {top: fieldTop, bottom, height} = group.getBoundingClientRect();
        if (fieldTop < top || bottom > top + list.clientHeight) {
            const inset = Math.max(0, (list.clientHeight - height) / 2);
            list.scrollTop += fieldTop - top - inset;
        }
    }

    function confirmFieldRemoval(field, list) {
        const dialog = id("inv-field-delete");
        dialog.querySelector("[data-field-name]").textContent = field.label || "New field";
        dialog.querySelector("[data-confirm]").onclick = () => {
            dialog.close();
            const index = draft.fields.indexOf(field);
            if (index < 0) return;
            const expanded = expandedFields();
            draft.fields.splice(index, 1);
            updateDraftState();
            drawFields(expanded);
            const summaries = list.querySelectorAll("summary");
            (summaries[Math.min(index, summaries.length - 1)] || id("inv-add")).focus();
        };
        dialog.showModal();
    }

    function drawFields(openFields) {
        const parent = id("inv-fields");
        const groups = document.createDocumentFragment();
        if (!draft.fields.length) {
            groups.append(element("p", "Add a field to define what this template extracts."));
        }
        draft.fields.forEach((field, i) => {
            const row = element("div");
            row.className = "inv-template-field";
            const group = element("details");
            group.dataset.field = i;
            group.open = openFields.has(field);
            const heading = element("summary");
            const number = element("span", "#" + (i + 1));
            number.className = "inv-field-number";
            const title = element("span", field.label || "New field");
            heading.append(number, " ", title);
            heading.addEventListener("click", event => {
                if (group.open) return;
                event.preventDefault();
                openOnly(group);
            });
            const controls = element("div");
            controls.className = "inv-template-field-controls";
            const label = control(field, "label", "Field label");
            label.addEventListener("input", () => {
                title.textContent = field.label.trim() || "New field";
            });
            const options = field.applicability === "conditional" ? applicability : applicability.slice(0, 2);
            const actions = element("div");
            actions.className = "inv-template-field-actions";
            const remove = iconAction("remove", "Delete field " + (i + 1));
            remove.className = "t-Button inv-field-remove";
            remove.addEventListener("click", () => confirmFieldRemoval(field, parent));
            const edit = iconAction("edit", "Edit field " + (i + 1));
            edit.className = "t-Button inv-field-edit";
            edit.addEventListener("click", () => {
                openOnly(group);
                controls.querySelector("input").focus({preventScroll: true});
            });
            const save = iconAction("save", "Save template from field " + (i + 1));
            save.className = "t-Button t-Button--hot inv-field-save";
            save.disabled = saveUnavailable();
            act(save, saveDraft, saveUnavailable);
            actions.append(remove, edit, save);
            controls.append(label, control(field, "key", "Field key"),
                control(field, "type", "Type", types), control(field, "applicability", "Applicability", options),
                control(field, "definition", "Description"), control(field, "labels", "Matching labels"));
            const panel = element("div");
            panel.className = "inv-template-field-panel";
            const clip = element("div");
            clip.append(controls);
            panel.append(clip);
            group.append(heading, panel);
            row.append(group, actions);
            groups.append(row);
        });
        parent.replaceChildren(groups);
        syncFieldToggle();
    }

    function drawTemplates(templates, emptyText = "No templates have been saved.", confirmDelete) {
        const rows = templates.map((template, i) => {
            const row = element("tr");
            cell(row, i + 1);
            cell(row, template.name);
            cell(row, template.prefix);
            cell(row, template.count);
            cell(row, "Active");
            const actions = cell(row);
            actions.className = "inv-template-actions-cell";
            const edit = iconAction("edit", "Edit fields for " + template.name, template.editUrl);
            const download = iconAction("download", "Download JSON for " + template.name);
            const remove = iconAction("remove", "Delete template " + template.name);
            act(download, async () => downloadDefinition(await fetchTemplate(template.id)));
            remove.setAttribute("aria-haspopup", "dialog");
            remove.addEventListener("click", () => confirmDelete(template));
            actions.append(edit, download, remove);
            return row;
        });
        if (!rows.length) {
            const row = element("tr");
            cell(row, emptyText).colSpan = 6;
            rows.push(row);
        }
        id("inv-template-list").replaceChildren(...rows);
        invoiceTableScroll(id("invoice-editor").querySelector(".inv-template-scroll"));
    }

    async function fetchTemplate(templateId) {
        const data = await apex.server.process("ABRIR", {x01:templateId}, {dataType:"json"});
        if (!data.definition) throw Error("The template is unavailable. Reload the list and try again.");
        return validate(JSON.parse(data.definition));
    }

    function act(target, fn, isDisabled = () => false) {
        (typeof target === "string" ? id(target) : target).addEventListener("click", async event => {
            const button = event.currentTarget;
            button.disabled = true;
            try { await fn(); }
            catch (e) { message(e.message || "The request failed. Check your session and try again.", true); }
            finally { button.disabled = isDisabled(); }
        });
    }

    function downloadDefinition(value) {
        const blob = new Blob([JSON.stringify(value, null, 2) + "\n"], {type:"application/json;charset=utf-8"});
        const link = element("a");
        link.download = value.name.replace(/[^\p{L}\p{N}_-]+/gu, "-") + ".json";
        link.href = URL.createObjectURL(blob);
        id("invoice-editor").append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(link.href), 2000);
        message("Download ready.");
    }

    function startList() {
        const importButton = document.querySelector(".inv-template-import");
        const fileInput = id("inv-json-file");
        let createUrl;
        const dialog = id("inv-template-delete");
        const confirm = dialog.querySelector("[data-confirm]");
        const cancel = dialog.querySelector("[data-cancel]");
        const error = dialog.querySelector("[role=alert]");
        let deleteTarget;
        document.body.append(dialog);
        function confirmDelete(template) {
            deleteTarget = template;
            dialog.querySelector("[data-template-name]").textContent = template.name;
            error.textContent = "";
            dialog.showModal();
        }
        cancel.addEventListener("click", () => dialog.close());
        dialog.addEventListener("cancel", event => {
            if (confirm.disabled) event.preventDefault();
        });
        confirm.addEventListener("click", async () => {
            confirm.disabled = cancel.disabled = true;
            error.textContent = "";
            try {
                const reply = await apex.server.process("DELETE_TEMPLATE", {x01:deleteTarget.id}, {dataType:"json", timeout:20000, error() {}});
                if (!reply.removed) {
                    error.textContent = "The template has changed. Close this dialog and reload the list.";
                    return;
                }
                dialog.close();
                if (await load()) message("Template deleted.");
                (document.querySelector(".inv-template-add") || importButton).focus();
            } catch {
                error.textContent = "The template could not be deleted. Reload the list before trying again.";
            } finally {
                confirm.disabled = cancel.disabled = false;
            }
        });
        async function load() {
            importButton.disabled = true;
            try {
                const data = await apex.server.process("ABRIR", {}, {dataType:"json"});
                drawTemplates(data.templates, undefined, confirmDelete);
                createUrl = data.createUrl;
                importButton.disabled = false;
                return true;
            } catch {
                drawTemplates([], "The saved templates could not be loaded.");
                message("Reload the page before editing saved templates.", true);
                return false;
            }
        }
        act(importButton, () => fileInput.click());
        fileInput.addEventListener("change", async () => {
            const file = fileInput.files[0];
            if (!file) return;
            importButton.disabled = true;
            try {
                if (file.size > 250000) throw Error("The JSON file exceeds 250 KB.");
                const definition = validate(JSON.parse((await file.text()).replace(/^\uFEFF/, "")));
                const token = crypto.randomUUID();
                sessionStorage.setItem(importKey(token), JSON.stringify(definition));
                apex.navigation.redirect(createUrl + "#import=" + token);
            } catch (error) {
                message(error instanceof SyntaxError ? "The file does not contain valid JSON." : error.message, true);
            } finally {
                fileInput.value = "";
                importButton.disabled = false;
            }
        });
        window.addEventListener("pageshow", event => {
            if (event.persisted) load();
        });
        return load();
    }

    function readImport() {
        const token = new URLSearchParams(location.hash.slice(1)).get("import");
        if (!token) return null;
        const key = importKey(token);
        const definition = sessionStorage.getItem(key);
        sessionStorage.removeItem(key);
        history.replaceState(history.state, "", location.pathname + location.search);
        if (!definition) throw Error("Import the JSON file again from Templates.");
        return validate(JSON.parse(definition));
    }

    function setSaving(active) {
        saving = active;
        syncSaveButtons();
    }

    async function saveDraft() {
        if (saveUnavailable()) return;
        const payload = JSON.stringify(validate({...draft, name:id("inv-name").value.trim()}));
        const snapshot = draftSnapshot();
        const chunks = Array.from(payload.matchAll(/[\s\S]{1,3000}/gu), match => match[0]);
        setSaving(true);
        message("Saving template…");
        try {
            const reply = await apex.server.process("GUARDAR", {x01:selectedId, f01:chunks}, {dataType:"json"});
            if (!reply?.id || !reply.editUrl) throw Error("The template could not be saved.");
            selectedId = reply.id;
            savedSnapshot = snapshot;
            updateDraftState();
            history.replaceState(history.state, "", reply.editUrl);
            message(modified ? "Template saved. You have newer unsaved changes." : "Template saved.");
        } finally {
            setSaving(false);
        }
    }

    function fitFieldList() {
        const fields = id("inv-fields");
        const region = fields.closest(".t-Region");
        if (!region || typeof invoiceScrollSpace !== "function") return;
        const fit = () => fields.style.setProperty("--inv-fields-height", `max(4rem, ${invoiceScrollSpace(region, fields)}px)`);
        const observer = new ResizeObserver(fit);
        for (const target of [region.querySelector(".t-Region-header"), id("inv-message"),
            id("inv-template-detail").querySelector(".inv-template-name"), fields.previousElementSibling,
            id("t_Footer")]) if (target) observer.observe(target);
        window.addEventListener("resize", fit);
        fit();
    }

    function bindTemplateBack() {
        const title = id("invoice-field-editor").closest(".t-Region")?.querySelector(".t-Region-title");
        if (!title || title.previousElementSibling?.matches(".inv-header-back")) return;
        const back = id("inv-template-back").content.firstElementChild.cloneNode(true);
        const dialog = id("inv-template-leave");
        title.before(back);

        function leave() {
            modified = false;
            apex.navigation.redirect(back.href, true);
        }

        back.addEventListener("click", event => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            if (saving) return;
            if (modified) dialog.showModal();
            else leave();
        });
        dialog.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());
        dialog.querySelector("[data-discard]").addEventListener("click", () => {
            dialog.close();
            leave();
        });
        act(dialog.querySelector("[data-save]"), async () => {
            dialog.close();
            await saveDraft();
            if (!modified) leave();
        }, saveUnavailable);
    }

    async function startDetail() {
        const save = document.querySelector(".inv-template-save");
        bindTemplateBack();
        const name = id("inv-name");
        selectedId = id("P11_TEMPLATE").value;
        save.disabled = true;
        try {
            const imported = !selectedId && readImport();
            draft = selectedId ? await fetchTemplate(selectedId) : imported || {name:"", fields:[]};
            name.value = draft.name;
            savedSnapshot = imported ? null : draftSnapshot();
            updateDraftState();
            drawFields(new Set(draft.fields.slice(0, 1)));
            id("inv-template-detail").hidden = false;
            message(imported ? "Template imported. Review its fields before saving." : "");
        } catch (error) {
            message(error.message || "Open the template again from Templates.", true);
            return;
        }
        if (!selectedId) name.focus();
        fitFieldList();
        const fields = id("inv-fields");
        fields.addEventListener("toggle", syncFieldToggle, true);
        id("inv-toggle-fields").addEventListener("click", event => {
            const open = event.currentTarget.getAttribute("aria-expanded") === "false";
            for (const group of fields.querySelectorAll("details")) group.open = open;
            syncFieldToggle();
        });
        name.addEventListener("input", updateDraftState);
        const deleteDialog = id("inv-field-delete");
        deleteDialog.querySelector("[data-cancel]").addEventListener("click", () => deleteDialog.close());
        window.addEventListener("beforeunload", event => {
            if (modified) {
                event.preventDefault();
                event.returnValue = "";
            }
        });
        act("inv-add", () => {
            if (draft.fields.length >= 100) throw Error("A template supports up to 100 fields.");
            const field = {label:"",key:"",type:"string",applicability:"optional",labels:[]};
            draft.fields.push(field);
            updateDraftState();
            drawFields(new Set([field]));
            id("inv-fields").lastElementChild.querySelector("input").focus();
        });
        act(save, saveDraft, saveUnavailable);
    }

    function start() {
        if (id("invoice-editor")) return startList();
        if (id("invoice-field-editor")) return startDetail();
    }
    return {start};
})();
