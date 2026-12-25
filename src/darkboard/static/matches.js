const matchDialog = document.querySelector("#match-dialog");
if (matchDialog) {
  window.DarkboardForms.wireFormDialog({
    dialog: matchDialog,
    openers: "#new-match",
    closeSelector: "[data-close-match]",
    endpoint: "/api/matches",
    buildPayload: (values) => ({
      white_id: values.get("white_id"),
      black_id: values.get("black_id"),
    }),
    fallbackError: "启动失败",
  });
}
window.DarkboardForms.reloadWhen("[data-match-running]", 500);
