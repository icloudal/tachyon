# Accessibility

Tachyon is used every day by people who operate infrastructure, with keyboard, mouse or assistive technology.
We want everybody to be able to use it.

## What Tachyon does today

- **Languages:** the interface is available in eight languages, follows the browser language and sets the
  `lang` attribute of the page, so screen readers use the right pronunciation.
- **Keyboard:** all actions are links, buttons or form fields. `Ctrl+B` collapses and expands the navigation,
  and widgets of a dashboard can be moved and resized with the arrow keys.
- **Screen readers:** icon-only buttons carry an `aria-label`, the job output is a live region (`role="log"`),
  confirmations use a native dialog, and the badge of failed jobs has a text for screen readers.
- **Not by color alone:** job states use icons and text in addition to color; failed, changed and unreachable
  hosts are also named in words.
- **Contrast:** light and dark mode; text, links and buttons meet WCAG AA. 47 pages were
  checked with axe-core in both modes.
- **Reduced motion:** with *reduce motion* enabled in the operating system, animations and transitions are
  switched off.

## Known gaps

- Ansible job output and stored names (templates, inventories) are shown as entered, not translated.
- Tested in Chrome only so far; Firefox and Safari have not been tested systematically.
- Zoom and text scaling have not been tested systematically.
- In a few collapsible headings the info button sits inside the heading; screen readers may announce both together.
- Some cells of charts are smaller than 24 pixels; the same numbers are available as CSV.
- Accessibility has not yet been checked by an independent audit against WCAG 2.2.

## Feedback

If something does not work for you, please open an issue with the label **accessibility** and describe what you
tried, which browser and which assistive technology you use. We treat accessibility problems as bugs.
