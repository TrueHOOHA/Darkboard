const matchDialog = document.querySelector("#match-dialog");
if (matchDialog) {
  const form = matchDialog.querySelector("#match-form");
  const error = form.querySelector(".form-error");
  document.querySelector("#new-match").addEventListener("click", () => matchDialog.showModal());
  matchDialog.querySelectorAll("[data-close-match]").forEach((button) => {
    button.addEventListener("click", () => matchDialog.close());
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submit = form.querySelector("button[type=submit]");
    submit.disabled = true;
    error.hidden = true;
    const values = new FormData(form);
    try {
      const response = await fetch("/api/matches", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ white_id: values.get("white_id"), black_id: values.get("black_id") }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "启动失败");
      matchDialog.close();
      window.location.reload();
    } catch (exception) {
      error.textContent = exception.message;
      error.hidden = false;
      submit.disabled = false;
    }
  });
}
if (document.querySelector("[data-match-running]")) {
  window.setTimeout(() => window.location.reload(), 500);
}
