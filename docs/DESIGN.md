# Design lock (existing system mode)
v21 already has a design system in static/index.html. v22 adds pages, not a new look.

- **Plant roles (line lead, quality lead):** `body[data-theme=lead]`. Dark operations surface for a plant floor
  screen. bg #0f1720, card #16212d, line #2a3a4b, ink #e6edf3, muted #94a3b8, one accent #38bdf8.
  Status: good #4ade80, warning #f59e0b, critical #dc2626. Andon tables use the existing mono style.
- **Type:** existing system stack; Consolas/SF Mono for readings, serials and times.
- **Density:** dense. Tables for units and change points; one detail panel per unit.
- **Layout:** existing fixed side nav + content. Signature move on the unit page: a horizontal route strip
  (frame and mast branches joining at truck assembly) above the step table.
- **Radius/elevation:** existing radii; borders, no new shadows.
- **Agent output:** existing purple agent tag; every suggestion shows "you decide" and its evidence.
