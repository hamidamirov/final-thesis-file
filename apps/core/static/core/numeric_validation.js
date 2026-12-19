(() => {
  "use strict";
  if (window.studentBudgetNumericValidation) return;
  window.studentBudgetNumericValidation = true;
  const config = document.getElementById("numeric-validation-messages");
  if (!config) return;
  const messages = JSON.parse(config.textContent);
  let sequence = 0;

  const attach = (input) => {
    if (input.dataset.numericReady !== undefined) return;
    input.dataset.numericReady = "";
    const money = input.hasAttribute("data-money-input");
    // Text inputs preserve pasted characters so invalid content cannot be silently
    // converted by number inputs (for example 1e3). The server validates again.
    const max = money ? 99999999.99 : Number(input.max || 99999999);
    input.type = "text";
    input.inputMode = money ? "decimal" : "numeric";
    if (!money) input.pattern = "[0-9]+";
    input.maxLength = money ? 11 : String(Math.floor(max)).length;
    let accepted = input.value;
    const feedback = document.createElement("span");
    feedback.id = `numeric-error-${++sequence}`;
    feedback.className = "numeric-input-error";
    feedback.setAttribute("role", "status");
    feedback.hidden = true;
    // Contributions use an input/button flex row: feedback belongs below it.
    const controls = input.closest(".goal-contribution-controls");
    (controls || input).insertAdjacentElement("afterend", feedback);
    input.setAttribute("aria-describedby", [input.getAttribute("aria-describedby"), feedback.id].filter(Boolean).join(" "));

    const problem = (value) => {
      if (value === "") return "";
      if (money) {
        if (!/^[0-9]*(?:[.,][0-9]{0,2})?$/.test(value)) return messages.moneyFormat;
        if (value.split(/[.,]/)[0].length > 8 || Number(value.replace(",", ".")) > max) return messages.moneyLimit;
      } else {
        if (!/^[0-9]+$/.test(value)) return messages.integerFormat;
        if (value.length > input.maxLength || Number(value) > max) return messages.integerLimit.replace("{limit}", String(max));
      }
      return "";
    };
    const show = (message) => {
      feedback.textContent = message;
      feedback.hidden = !message;
      input.classList.toggle("numeric-input-invalid", Boolean(message));
      if (message) input.setAttribute("aria-invalid", "true");
      else input.removeAttribute("aria-invalid");
      input.setCustomValidity(message);
    };
    input.addEventListener("beforeinput", (event) => {
      if (!event.cancelable || event.isComposing || event.data === null || !event.inputType.startsWith("insert")) return;
      const start = input.selectionStart ?? input.value.length;
      const end = input.selectionEnd ?? start;
      const candidate = input.value.slice(0, start) + event.data + input.value.slice(end);
      const message = problem(candidate);
      if (message) { event.preventDefault(); show(message); }
    });
    input.addEventListener("paste", (event) => {
      const text = event.clipboardData?.getData("text");
      if (text === undefined) return;
      const start = input.selectionStart ?? input.value.length;
      const end = input.selectionEnd ?? start;
      const message = problem(input.value.slice(0, start) + text + input.value.slice(end));
      if (message) { event.preventDefault(); show(message); }
    });
    // Capture runs before calculator listeners, including for paste/autofill.
    input.addEventListener("input", () => {
      const message = problem(input.value);
      if (message) input.value = accepted;
      else accepted = input.value;
      show(message);
    }, true);
    input.addEventListener("blur", () => {
      if (money && input.value && !/^(?:[0-9]+(?:[.,][0-9]{1,2})?|[.,][0-9]{1,2})$/.test(input.value)) show(messages.moneyFormat);
      if (!money && input.value && input.min && Number(input.value) < Number(input.min)) {
        input.setCustomValidity(messages.integerFormat);
        show(messages.integerFormat);
      }
    });
  };
  const scan = (root) => {
    if (root.matches?.("input[data-money-input], input[type='number']")) attach(root);
    root.querySelectorAll?.("input[data-money-input], input[type='number']").forEach(attach);
  };
  scan(document);
  // Django admin inline forms can add numeric inputs after initial rendering.
  new MutationObserver((mutations) => mutations.forEach((mutation) => mutation.addedNodes.forEach((node) => {
    if (node.nodeType === 1) scan(node);
  }))).observe(document.body, { childList: true, subtree: true });
})();
