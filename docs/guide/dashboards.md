# Dashboards

<p>
  <img src="../assets/board-security.png" alt="Dashboard for security" width="49%">
  <img src="../assets/board-windows.png" alt="Dashboard for Windows servers in dark mode" width="49%">
  <img src="../assets/board-databases.png" alt="Dashboard for databases" width="49%">
  <img src="../assets/board-patch-day.png" alt="Dashboard for a patch day" width="49%">
</p>

## Overview of a project

Every project has its own start page under **Project › Overview**: its size, jobs, failures, drift, approvals, next schedules and open
cards. A new project shows the steps up to the first job there instead.

- **Overview ▾** at the top switches the view: ready-made ones for errors, hosts, duration and control, or any of your
  dashboards. They show this project; a widget with its own project keeps it, and Tachyon remembers your choice.
- The sliders button customizes the overview with the same editor as a dashboard. It applies to you only. The reset button
  in the editor brings the original back.

## Create one

Click **+** next to the tabs. Choose a template, for example **Errors** or **Wall screen**, start with an empty one or load a
file from a colleague. Then:

- **Add widget** shows all widgets by topic. **Custom chart** lets you choose metric, grouping and display yourself.
- Drag the title to move a widget. It stays exactly where you drop it, widgets underneath move down. Drag the right or
  bottom edge or the corner to change the size. By keyboard: arrows move, Shift and arrows resize.
- The pencil on **Overview** edits it for you alone. The reset button in the editor brings the original back.
- Empty places show a **+**. A click adds a widget exactly there.
- **Fill gaps** enlarges widgets that have empty space next to them.
- Undo with `Ctrl+Z`, redo with `Ctrl+Y`.

Do not forget to save. **Customize** opens a dashboard again.

## Make it your own

The sliders button of a widget opens its settings: title, project, period, filters and, for charts, the look with 15
colors, line shape, fill and legend.

- **Style** offers different designs for numbers, rankings, rings, gauges and status histories. **Automatic** alternates
  them, so that a dashboard does not look monotonous.
- With **Automatic**, every widget gets a different color, starting with the color of the dashboard. Only the first failure
  chart is red. Green, yellow and red for a status keep their meaning, so those widgets have no color to choose.
- Notes and **Longest jobs** can have a color as well.
- **Warning at** and **Critical at** color a number or a gauge.
- Move the mouse over an area, a line or a piece of a ring: it stands out, the others fade. The legend does the same.

**Settings** at the top apply to the whole dashboard: period, automatic refresh, color, home page and sharing.

## Use it

- A click on a bar, a line or a number opens the jobs behind it.
- **All projects** at the top shows the whole dashboard for one project. Tachyon remembers your choice. A widget with its own
  project keeps it.
- The download button at the top saves the data of all charts in one CSV file, for the period you see.
- Long tables scroll inside the widget, the column titles stay in place. Rankings, and everything on a wall display, show
  as many rows as fit and say how many more there are.

## Share

Under **Settings**, choose a project or a team. **Others may edit** allows changes. Everyone only sees data of projects they
are a member of, even in a shared dashboard.

The download button at the top also saves the layout as a file (JSON), to pass it on or keep it.

## Wall display

The full screen button hides everything but the widgets. The play button shows your dashboards one after another. For each
one you decide under **In the slideshow** how long it stays, or whether it is left out. Moving the mouse holds the current
dashboard for a moment. Keys: arrow keys to switch, space to pause, Esc to leave.

To start directly in this view, add `?tv=slides` to the address, and `&sec=20` for 20 seconds each.

## Alerts

A dashboard only helps if someone looks at it. An [alert](automation.md#alerts) watches a number for you and sends a message, for
example when the success rate falls below 90 percent.
