(() => {
  document.querySelectorAll('[data-password-strength]').forEach(panel => {
    if (panel.dataset.ready) return;
    panel.dataset.ready = 'true';
    const input = document.getElementById(panel.dataset.passwordStrength);
    if (!input) return;
    const update = () => {
      const value = input.value;
      const rules = {length: Array.from(value).length >= 8, upper: /\p{Lu}/u.test(value),
        lower: /\p{Ll}/u.test(value), digit: /\p{Nd}/u.test(value),
        special: /[^\p{L}\p{N}\p{C}\s]/u.test(value)};
      const score = Object.values(rules).filter(Boolean).length;
      panel.querySelector('progress').value = score;
      const level = score === 5 ? 'strong' : score >= 3 ? 'medium' : 'weak';
      panel.dataset.level = level;
      panel.querySelector('[data-strength-label]').textContent = panel.dataset[level];
      panel.querySelectorAll('[data-rule]').forEach(row => {
        const passed = rules[row.dataset.rule];
        row.classList.toggle('passed', passed);
        row.querySelector('span').textContent = passed ? '✓' : '○';
      });
    };
    input.addEventListener('input', update);
    update();
  });
  document.querySelectorAll('[data-username-limit]').forEach(input => {
    if (input.dataset.limitReady) return;
    input.dataset.limitReady = 'true';
    const warning = document.createElement('p');
    warning.className = 'username-limit-warning';
    warning.setAttribute('role', 'status');
    warning.textContent = input.dataset.limitMessage;
    warning.hidden = true;
    input.after(warning);
    const tooLong = text => Array.from(input.value).length - (input.selectionEnd - input.selectionStart) + Array.from(text).length > 12;
    input.addEventListener('beforeinput', event => {
      if (event.data && tooLong(event.data)) warning.hidden = false;
    });
    input.addEventListener('paste', event => {
      warning.hidden = !tooLong(event.clipboardData.getData('text'));
    });
    input.addEventListener('input', () => { if (Array.from(input.value).length < 12) warning.hidden = true; });
  });
})();
