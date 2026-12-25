(() => {
  const responseBody = async (response) => {
    try {
      return await response.json();
    } catch {
      return {};
    }
  };

  const wireFormDialog = ({
    dialog,
    openers,
    closeSelector,
    endpoint,
    method = "POST",
    buildPayload,
    onSuccess = () => window.location.reload(),
    validate = () => {},
    onOpen = () => {},
    onClose = () => {},
    fallbackError = "操作失败，请重试。",
  }) => {
    const form = dialog.querySelector("form");
    const error = form.querySelector(".form-error");
    const submit = form.querySelector("button[type=submit]");
    const buttons = typeof openers === "string" ? document.querySelectorAll(openers) : openers;

    const showError = (message) => {
      error.textContent = message;
      error.hidden = false;
    };
    buttons.forEach((button) => button.addEventListener("click", () => {
      error.hidden = true;
      onOpen(button);
      dialog.showModal();
    }));
    dialog.querySelectorAll(closeSelector).forEach((button) => {
      button.addEventListener("click", () => dialog.close());
    });
    dialog.addEventListener("close", onClose);

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      error.hidden = true;
      const values = new FormData(form);
      try {
        validate(values);
      } catch (exception) {
        showError(exception.message);
        return;
      }
      submit.disabled = true;
      try {
        const target = typeof endpoint === "function" ? endpoint(values) : endpoint;
        const response = await fetch(target, {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(buildPayload(values)),
        });
        const body = await responseBody(response);
        if (!response.ok) {
          const detail = typeof body.detail === "string" ? body.detail : fallbackError;
          throw new Error(detail);
        }
        dialog.close();
        await onSuccess(body);
      } catch (exception) {
        showError(exception.message || fallbackError);
      } finally {
        submit.disabled = false;
      }
    });
  };

  const reloadWhen = (selector, delay) => {
    if (document.querySelector(selector)) {
      window.setTimeout(() => window.location.reload(), delay);
    }
  };

  window.DarkboardForms = { wireFormDialog, reloadWhen };
})();
