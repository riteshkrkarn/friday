export function activate(ctx) {
  ctx.registerView({
    id: "export", name: "Friday study export",
    async mount(container, signal) {
      const intro = document.createElement("p");
      intro.textContent = "Select up to 30 sessions. The export contains titles, dates, session types and unfinished work indicators. Open the file in Friday → Skills.";
      const list = document.createElement("div");
      const button = document.createElement("button");
      button.textContent = "Download selected summaries";
      button.disabled = true;
      const feedback = document.createElement("p");
      feedback.setAttribute("role", "status");
      container.replaceChildren(intro, list, button, feedback);
      const selected = new Set();
      try {
        const rows = await ctx.call("choices", null);
        if (signal.aborted) return;
        for (const row of rows) {
          const label = document.createElement("label");
          label.style.display = "block";
          const checkbox = document.createElement("input");
          checkbox.type = "checkbox";
          checkbox.addEventListener("change", () => {
            if (checkbox.checked) selected.add(row.id);
            else selected.delete(row.id);
            button.disabled = !selected.size || selected.size > 30;
          }, { signal });
          label.append(checkbox, " " + row.title);
          list.append(label);
        }
        if (!rows.length) feedback.textContent = "No completed or idle study sessions are available.";
      } catch {
        feedback.textContent = "Could not load session summaries.";
      }
      button.addEventListener("click", async () => {
        try {
          const data = await ctx.call("export", [...selected]);
          if (signal.aborted) return;
          const a = document.createElement("a");
          a.href = URL.createObjectURL(new Blob([JSON.stringify(data)], { type: "application/json" }));
          a.download = "friday-study.json";
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        } catch {
          feedback.textContent = "Check the selection and reopen this view.";
        }
      }, { signal });
    },
  });
  ctx.registerAction({
    id: "open-export", name: "Export for Friday",
    run: () => ctx.app.openView("export"),
  });
  ctx.placeAction({ id: "export-sidebar", actionId: "open-export", location: "sidebar" });
}
