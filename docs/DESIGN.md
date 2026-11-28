# Design notes and the AI-flag audit

This file records how Grinlite's logo, dashboard and copy were designed, and the audit that
rejected the first, AI-looking version. Screenshots of the dashboard: [light](img/dashboard-light.jpg),
[dark](img/dashboard-dark.jpg).

## What the design has to do

The dashboard is a utility screen: an engineer (or a judge watching the demo) follows one run
from a failing commit to a verified fix. Its one job is to make the evidence readable while the
run happens: which change broke the build, what the model did, what was checked, and how to stop it.

That sets the rules:

- **Light by default, dark when the system asks.** Follows `prefers-color-scheme`.
- **Content first, chrome quiet.** No glow, no gradients, no decoration that doesn't carry information.
- **One accent colour, used only for meaning.** Green means proven, red means fault, amber means a human should look.
- **Words from the user's side.** Steps are "Find culprit" and "Test undo", not `LOCALIZE` and `ROLLBACK-CHECK`.
- **Motion only where it explains.** Trial rows fade in as they happen; meters move with `transform`; nothing loops.

## The logo

**Mark: a lens.** A straight line (a line of code) runs through a glass lens. Inside the lens one piece of
the line is displaced and slightly magnified, the way a real lens bends and enlarges what is behind it, and
it is lit green: the one line that is off, seen through Grinlite's glass. The lens sits off-centre on purpose;
a centred circle with a bar in it reads as a face.

It comes in two renderings from the same geometry ([`brand/make_logo.py`](../brand/make_logo.py)):

- **Glass** (`grinlite-mark-app.svg`): the app icon and window badge. A dark squircle tile (continuous-curvature
  corners, not `border-radius`), a translucent lens with a rim that catches light top-left and a short specular
  arc. These highlights describe the material; there is no outer glow.
- **Flat ring** (`grinlite-mark.svg`): README, favicon, small sizes, one colour. A thin ring and the line.

**Wordmark:** `grinlite` in Satoshi Medium, from real font outlines (fontTools).

**History.** The first mark (a glowing lamp over a segmented smile) read as an emoji. The second (a sliced
disc with one slice dropped) was solid but had no relation to glass once the product became a glass desktop
app. The lens keeps the "one piece is off" idea and makes the material part of the mark.

## The desktop window

Grinlite runs as a frameless window over the desktop ([`src/grinlite/desktop.py`](../src/grinlite/desktop.py)).
Rules taken from Microsoft's acrylic guidance and Apple's Liquid Glass guidance:

- **Background acrylic on a transient surface.** The window is the only glass layer. Sections inside are
  separated by hairlines, never by their own translucent panels (no glass on glass).
- **A light tint over the acrylic** keeps text legible on any wallpaper; it gets stronger under
  `prefers-reduced-transparency`, and Windows itself switches acrylic to solid when transparency effects are
  off, on battery saver, or when the window is inactive.
- **No accent-coloured text on acrylic** (it fails contrast at 14 px). Green and red appear as small fills:
  the culprit column, the step bar, the pass/fail markers.
- **The window follows the system theme** (dark or light acrylic, `DWMWA_USE_IMMERSIVE_DARK_MODE`) and has
  Windows 11 rounded corners.
- **Layout for a narrow window:** one column, in the order you need it: status, culprit search, result, flags,
  activity, limits. Stop is pinned at the bottom with the two shortcuts next to it.
- **Shortcuts:** Ctrl+Alt+G shows or hides; Ctrl+Alt+Backspace stops the run from anywhere. Both use the native
  `RegisterHotKey` API (no keyboard hook, no admin rights). A Start-menu shortcut carries the Ctrl+Alt+G hotkey,
  so Grinlite starts from the keyboard when it is not running; a second launch toggles the running window.

Screenshots from real runs on Windows 11: [fixed](img/desktop-fixed.png), [stopped by the kill shortcut](img/desktop-killed.png).

## The audit

Every item below was found in the first version (the dark dashboard, the first research board and
the first logo) and fixed. Sources for the rules: Emil Kowalski's design-engineering checklist, the
taste/anti-slop skill's AI-tell list, Apple HIG restraint guidance, and UI/UX Pro Max's pre-delivery checklist.

### Logo

| Before | After | Why |
| --- | --- | --- |
| Green lamp with a radial gradient and a glow halo | Flat fills only | Glow and gradient are the most common AI-logo tells, and they collapse at small sizes |
| Dark rounded-square "app icon" tile around every use | Tile only for the app icon; the mark stands alone | A tile is a container, not an identity |
| A dot above a segmented smile (reads as an emoji face) | A lens with the one displaced line (second attempt, a sliced disc, was replaced: it did not fit a glass app) | Friendly-bot faces are a cliché; the new shape says what the product does |
| Five thin arc segments | Four solid slices with wide gaps | Thin parts disappeared at 32 px and below |
| Hand-drawn monoline wordmark with a green dot on the "i" | Real typeface (now Satoshi Medium) as outlines | The hand-drawn letters looked amateur; the coloured i-dot is a common AI gimmick |

### Dashboard (build)

| Before | After | Why |
| --- | --- | --- |
| Near-black page with one acid-green accent | Light page, automatic dark mode | Black plus one glowing accent is the default AI developer-tool look |
| Uppercase, letter-spaced label on every card (TIMELINE, NOW, POLICY FLAGS) | Sentence-case titles ("Culprit search", "Activity") | Small tracked caps above every block is the most repeated AI layout tell |
| Unicode glyphs as icons (✓ ✗ ⚑ ⛔ ◆ ✎ ⇪ ■) | Words and colour (PASS, FAIL, "refused") with no icons | Glyph icons render differently per font and add noise without meaning |
| Glowing status dots and pills with halo shadows | Plain status text in the top bar | Decorative dots that don't carry state are a known tell |
| Four equal "stat cards" across the top | One "Limits for this run" panel with labelled rows | Equal-card rows are a template pattern; the limits belong together |
| Internal step names (`INTAKE`, `LOCALIZE`, `ROLLBACK-CHECK`) | "Reproduce", "Check environment", "Find culprit", "Test undo", "Ask model", "Verify", "Save branch" | Name things by what the user recognises, not by how the code is built |
| Raw JSON in the activity log (`{"path": "shop/pricing.py"}`) | Plain lines ("read shop/pricing.py", "stated a diagnosis") | The log is for people |
| Each injection match listed as its own flag (12 rows) | One flag per kind and place, matches listed inside it | Repetition hid the signal |
| `transition: width .3s` on the meters | `transform: scaleX()` with a custom ease-out curve | Only animate transform and opacity |
| STOP button with a glow ring, label "■ STOP" | Solid red button, label "Stop run", press feedback `scale(0.97)` | Labels say what happens; buttons respond to the press |
| No focus styles, no reduced-motion handling | Visible `:focus-visible` ring; transitions off under `prefers-reduced-motion` | Accessibility baseline |
| Headings and data in one system font | IBM Plex Sans for text, JetBrains Mono for data, tabular figures | Type does the hierarchy; numbers don't jitter as they change |

### Research board (design)

| Before | After | Why |
| --- | --- | --- |
| An eyebrow label with a green dot above every section | No eyebrows | Max one per three sections; the dot carried no state |
| A six-line display headline | A plain title and a short paragraph | Oversized headlines that shout are a tell |
| Dark "insight" callout box with green highlighted phrases | Normal paragraph | The callout-with-highlights pattern reads as generated |
| Four equal screenshot cards with green and red pill tags | A two-column list: image, then one plain sentence | Equal-card grids and pill tags are template patterns |
| A hand-built ASCII and div wireframe of the dashboard | Screenshots of the real dashboard | Real product beats a fake preview |

### Copy

| Before | After | Why |
| --- | --- | --- |
| "Deterministic first, model last, receipts always." | "It finds the culprit with tests before it asks a model, and checks every fix itself." | Three-beat slogans are an AI rhythm |
| "The model proposes, the harness disposes." | "The model can suggest a fix; only the harness can apply it." | Wordplay that needs decoding |
| "The model is the expensive, untrusted contractor" | "Call the model last, and check what it returns" | Plain statement of the rule |
| "Nowhere to go" (SAFETY.md heading) | "Limited reach" | Say what it means |
| "A dial that grins", "It looks like something that measures, because it does." | Removed | Cute lines that sound clever but say nothing |
| Middle dots (`·`) as the separator in every metadata line | Commas, or separate lines | Over-used dots are a known tell |
| Em-dashes in the dashboard | None anywhere in the product | The em-dash is the most common AI writing tell |

## Checks run after the fixes

- No em-dashes or en-dashes in any product file, doc or the dashboard (`grep` over the repo).
- Body text contrast on the light page: ink `#16191B` and secondary `#565D60` on `#FAFAF9` both pass WCAG AA.
- Signal green is used for fills and marks only; green text uses the darker `#0A7A50` (light) and `#4ED8A0` (dark).
- Dashboard checked live in a browser at 1440 px, in light and dark mode, through a full run.
