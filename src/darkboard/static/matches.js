const matchDialog = document.querySelector("#match-dialog");
if (matchDialog) {
  const form = matchDialog.querySelector("#match-form");
  const kindSelect = form.elements.namedItem("game_kind");
  const firstLabel = form.querySelector("[data-first-side-label]");
  const secondLabel = form.querySelector("[data-second-side-label]");
  const updateLabels = () => {
    const xiangqi = kindSelect.value === "xiangqi";
    firstLabel.textContent = xiangqi ? "红方 AI" : "白方 AI";
    secondLabel.textContent = xiangqi ? "黑方 AI" : "黑方 AI";
  };
  kindSelect.addEventListener("change", updateLabels);
  updateLabels();
  window.DarkboardForms.wireFormDialog({
    dialog: matchDialog,
    openers: "#new-match",
    closeSelector: "[data-close-match]",
    endpoint: "/api/matches",
    buildPayload: (values) => ({
      white_id: values.get("white_id"),
      black_id: values.get("black_id"),
      game_kind: values.get("game_kind"),
    }),
    fallbackError: "启动失败",
  });
}
window.DarkboardForms.reloadWhen("[data-match-running]", 500);
