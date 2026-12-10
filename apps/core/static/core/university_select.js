(() => {
  "use strict";
  function enhance(select) {
    if (select.dataset.enhanced) return;
    select.dataset.enhanced = "true";
    const options = Array.from(select.options).filter(o => o.value).map(o => ({value:o.value, label:o.textContent}));
    const wrapper = document.createElement("div"); wrapper.className = "university-picker";
    const input = document.createElement("input"); input.type = "search";
    input.id = select.id; select.id += "_fallback";
    input.name = select.name; select.removeAttribute("name");
    input.value = select.value; input.required = select.required; select.required = false;
    input.placeholder = select.dataset.placeholder; input.autocomplete = "off";
    input.setAttribute("role", "combobox"); input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    for (const attr of ["aria-describedby", "aria-invalid"]) if (select.hasAttribute(attr)) input.setAttribute(attr, select.getAttribute(attr));
    const list = document.createElement("div"); list.id = input.id + "_choices";
    list.className = "university-options"; list.setAttribute("role", "listbox"); list.hidden = true;
    input.setAttribute("aria-controls", list.id);
    select.before(wrapper); wrapper.append(input, list, select); select.hidden = true;
    const normalize = v => v.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase().trim();
    const known = new Map(options.map(o => [normalize(o.value), o.value]));
    known.set("vilnius tech", "Vilnius Gediminas Technical University"); known.set("vgtu", "Vilnius Gediminas Technical University");
    let matches = [], active = -1;
    const close = () => {list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); active = -1;};
    function validate() { input.setCustomValidity(!input.value || known.has(normalize(input.value)) ? "" : select.dataset.invalid); }
    function choose(option) {input.value = option.value; select.value = option.value; validate(); close(); input.dispatchEvent(new Event("change", {bubbles:true}));}
    function render() {
      const query = normalize(input.value);
      matches = options.filter(o => normalize(o.label).startsWith(query));
      const seen = new Set(matches.map(o => o.value));
      matches.push(...options.filter(o => !seen.has(o.value) && normalize(o.label).includes(query)));
      if (["vilnius tech", "vgtu"].some(alias => alias.startsWith(query))) {
        const tech = options.find(o => o.value === "Vilnius Gediminas Technical University");
        if (tech) matches.unshift(tech);
      }
      matches = Array.from(new Map(matches.map(o => [o.value, o])).values()).slice(0, 40);
      list.replaceChildren(); active = -1;
      matches.forEach((option, i) => {
        const row = document.createElement("div"); row.id = list.id + "_" + i;
        row.setAttribute("role", "option"); row.setAttribute("aria-selected", "false"); row.textContent = option.label;
        row.addEventListener("mousedown", e => e.preventDefault()); row.addEventListener("click", () => choose(option)); list.append(row);
      });
      if (!matches.length) {const empty = document.createElement("p"); empty.textContent = select.dataset.empty; empty.setAttribute("role", "status"); list.append(empty);}
      list.hidden = false; input.setAttribute("aria-expanded", "true"); input.removeAttribute("aria-activedescendant");
    }
    input.addEventListener("input", () => {validate(); render();});
    input.addEventListener("focus", render);
    input.addEventListener("blur", () => {if (known.has(normalize(input.value))) input.value = known.get(normalize(input.value)); validate(); setTimeout(close, 150);});
    input.addEventListener("keydown", e => {
      if (e.key === "Escape") {close(); return;}
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault(); if (list.hidden) render(); if (!matches.length) return;
        active = (active + (e.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length;
        Array.from(list.children).forEach((row,i) => row.setAttribute("aria-selected", String(i === active)));
        input.setAttribute("aria-activedescendant", list.children[active].id); list.children[active].scrollIntoView({block:"nearest"});
      } else if (e.key === "Enter" && !list.hidden && active >= 0) {e.preventDefault(); choose(matches[active]);}
    });
    input.form?.addEventListener("submit", () => {if (known.has(normalize(input.value))) input.value = known.get(normalize(input.value));});
  }
  const init = () => document.querySelectorAll("select[data-university-select]").forEach(enhance);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
