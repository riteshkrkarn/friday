// Read-only LearnHarness companion. Never read messages, settings or credentials.
exports.activate = function activate(ctx) {
  function sessions() {
    return ctx.learning.listSessions().filter(row => !row.busy && !row.compacting);
  }
  ctx.handle("choices", () => sessions().map(({ id, title }) => ({ id, title })));
  ctx.handle("export", ids => {
    if (!Array.isArray(ids) || ids.length < 1 || ids.length > 30 ||
        new Set(ids).size !== ids.length) throw new Error("Choose 1 to 30 sessions.");
    const byId = new Map(sessions().map(row => [row.id, row]));
    return {
      format: "friday-study-v1",
      sessions: ids.map(id => {
        const row = byId.get(id);
        if (!row || !["teach", "practice"].includes(row.kind)) {
          throw new Error("A session changed. Refresh the view.");
        }
        return {
          title: Array.from(row.title.replace(/\s+/g, " ").trim()).slice(0, 150).join("") || "Untitled",
          kind: row.kind === "teach" ? "teaching" : "practice",
          pending: row.pendingProblem ? "exercise" : row.pendingQuestion ? "question" : "none",
          updated_at: new Date(row.updatedAt).toISOString(),
        };
      }),
    };
  });
};
