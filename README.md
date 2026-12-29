# Sterling -80°C Lab Freezer — Interactive 3D Inventory Visualizer

An interactive, 3D web application for visualizing, navigating, and managing biological samples stored in a **Sterling -80°C** ultra-low temperature laboratory freezer. Designed to replace multi-tab Excel spreadsheets, the app lets researchers visually open the freezer, pull out racks, open 9×9 or 10×10 cryoboxes, and locate specific vials in seconds—minimizing the time the freezer door stays open.

## Physical Freezer Hierarchy & Data Model
The application mirrors the exact physical layout of the lab's **Sterling -80** freezer:
1. **Freezer Level (`Sterling -80`):**
   - **5 Shelves** (`Shelf 1` to `Shelf 5`, top to bottom).
   - **5 Racks per Shelf** (`Rack 1` to `Rack 5`, left to right) — **25 racks total**.
2. **Rack Level (e.g., `4-1`):**
   - **5 Vertical Rack Shelves** (`A` to `E`, top to bottom).
   - **5 Depth Positions** (`1` to `5`, from `1 = inwards` at the back to `5 = outwards` at the front) — **25 box slots per rack**.
3. **Box Level (e.g., `4-1-A1`):**
   - Coordinate format: `<Shelf>-<Rack>-<RackShelf><Depth>` (e.g., `4-1-A1`).
   - Metadata: Box title/description (e.g., `Orly cell lines 10/23`), box style/color (e.g., `Plastic Box`, `Pink box`), and grid dimensions (**`9×9`** = 81 slots `A1–I9`, or **`10×10`** = 100 slots `A1–J10`).
4. **Vial / Tube Level (4 fields per well + color coding):**
   - **Sample / Cell Line Name** (e.g., `mCherry`, `HEK293 Trex PEX19 KO p.33`, `HT29`, `Vero`, `U2OS`, `A549`, `HCT 116`, `MCF7 p.11`, `MDA MB 231 P8`, `293T 17`, `siRNA aliquots`).
   - **Freezing Date** (validated `YYYY-MM-DD` / `DD/MM/YYYY` format to prevent formatting errors).
   - **Growth Media / Buffer** (optional text field).
   - **Freezing Person** (e.g., `Orly`, `Keren`).
   - **Automatic Color Coding:** Vials are color-coded by sample/cell line name for rapid visual scanning.

## Core Features (Version 1)
- **Interactive 3D Freezer Navigation:**
  - **Freezer View:** Click the `Sterling -80` freezer door to swing it open in 3D and inspect all 5 shelves and 25 racks with occupancy indicators.
  - **Rack Drawer View:** Click any rack (e.g., `4-1`) to slide it out in 3D, revealing the 5×5 matrix (`A–E` × `1–5` inwards-to-outwards) of box slots.
  - **Cryobox Interior View:** Click an occupied box to lift its lid and display its `9×9` or `10×10` grid of color-coded vials, or click an empty slot to create a new `9×9` or `10×10` box.
- **Vial Inspection, Editing & Bulk Fill:**
  - Click any well to view or edit the 4 sample fields in a side panel, or select multiple wells (e.g., an entire row) to batch-populate identical replicates at once.
- **Global Sample Search & 3D Highlight:**
  - Search by cell line/sample name (e.g., `PEX19`, `U2OS`, `siRNA`) or researcher name (`Orly`, `Keren`) to highlight matching racks, boxes, and exact vial coordinates.
- **Persistent Storage & Pre-loaded Lab Demo Data:**
  - Stores all inventory data locally in a SQLite database (auto-initialized on first run) pre-populated with realistic sample boxes (`4-1-A1` 9×9 cell line box, `4-1-A2` 10×10 mammalian Pink box, and `4-2-A1` to `4-2-A5` siRNA aliquot boxes).

## New Features & Enhancements (Version 2)
Building on the core Version 1 application, Version 2 introduces multi-user security, Excel interoperability, box relocation, mobile usability, and expanded test coverage:

- **User Authentication, RBAC & Admin Panel:**
  - Added a dedicated login and self-registration screen (`templates/login.html`) backed by hashed password storage (`werkzeug.security`) in SQLite.
  - Implemented three role-based access control (RBAC) levels: **`viewer`** (read-only), **`editor`** (create, edit, move, and import inventory), and **`admin`** (full access plus user management).
  - Server-side protection enforces permissions across all write API endpoints, while the UI automatically hides or disables edit, delete, import, and move controls for `viewer` accounts.
  - Self-registered accounts default to `viewer`. Admins can promote/change roles, reset passwords, and delete accounts via the built-in **Users** management modal.
- **Excel (`.xlsx`) Import & Export:**
  - **Import Excel (`POST /api/import`):** Interactive importer (`excel_importer.py`) supporting `.xlsx` files with selectable conflict modes (replace, skip, or wipe) and validation that rejects non-`.xlsx` or corrupted files.
  - **Export Excel (`GET /api/export`):** One-click **Export Excel** button in the top bar that generates a downloadable `sterling_80_freezer_inventory.xlsx` workbook containing two formatted sheets: `Summary` (box metadata and vial counts) and `All Vials` (flat table of every sample).
- **Box Relocation (`Move Box`):**
  - Added a `Move box to another slot` control inside **Box Settings** (`POST /api/box/<code>/move`) so researchers can relocate an existing cryobox—along with all of its vials—to any empty coordinate (e.g., `4-2-B3`) without deleting and recreating it.
- **Mobile & Tablet Responsiveness:**
  - Added responsive CSS (`@media (max-width: 900px)`) so the header controls, 3D freezer canvas, side inspector panel, cryobox grids (`9×9` and `10×10`), and modals adapt cleanly to phone and tablet screens for convenient freezer-side lookups.
- **Expanded Automated Test Suite (`test_app.py`):**
  - Expanded `pytest` coverage to **12 passing tests** verifying authenticated access, `viewer` permission restrictions (`403`), box moving, valid `.xlsx` export structure, and rejection of invalid/corrupted `.xlsx` imports.
- **Distinct Box & Per-Box Vial Color Coding:**
  - **Per-Slot Cryobox Colors (`boxColorFor` / `BOX_SLOT_PALETTE`):** Replaced style-only box coloring and removed the light gray placeholder tone (using Deep Slate `#64748b` / `#334155` instead), assigning each box inside a drawer a distinct color based on its physical coordinate (`shelf-rack-drawer-depth`) so neighboring boxes are immediately distinguishable in 3D and the sidebar.
  - **Per-Box Dynamic Vial Palette (`buildBoxColorMap`):** Replaced the global vial color hash with a per-box dynamic mapping of unique sample names to a 25-color high-contrast palette (with golden-angle HSL fallback for >25 sample types), preventing color collisions between different cell lines/samples inside the same cryobox.

### Future Roadmap (Post-Course)
In the final stage of the project, the goal is to manually enter the remaining cryoboxes so the database reflects a complete, accurate picture of the lab's real **Sterling -80°C** freezer, deploy the application live (e.g., on **PythonAnywhere** with production environment variables for `SECRET_KEY`, `ADMIN_USERNAME`, and `ADMIN_PASSWORD`), and place a printed **QR code** on the freezer door linking directly to the live site for everyday lab use. This final data-entry and live deployment phase is planned as a future continuation beyond the scope of the course timeline.

## Project Structure
```text
sterling-80-freezer/
├── app.py                 # Flask server, REST API endpoints, auth, and SQLite initialization
├── database.py            # SQLite schema, seed data, users/RBAC, and CRUD/search helpers
├── excel_importer.py      # Interactive .xlsx Excel importer with conflict handling
├── requirements.txt       # Python dependencies
├── test_app.py            # Automated pytest suite (12 tests)
├── README.md              # Project specification and setup guide
└── templates/
    ├── index.html         # Interactive 3D CSS/JS freezer, rack, box, and mobile-responsive UI
    └── login.html         # User authentication and self-registration screen