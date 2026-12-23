# Sterling -80°C Lab Freezer — Interactive 3D Inventory Visualizer

An interactive, 3D web application for visualizing, navigating, and managing biological samples stored in a **Sterling -80°C** ultra-low temperature laboratory freezer. Designed to replace multi-tab Excel spreadsheets, the app lets researchers visually open the freezer, pull out racks, open 9×9 or 10×10 cryoboxes, and locate specific vials in seconds—minimizing the time the freezer door stays open.

## Physical Freezer Hierarchy & Data Model
The application mirrors the exact physical layout of the lab's **Sterling -80** freezer:
1. **Freezer Level (`Sterling -80`):**
   * **5 Shelves** (`Shelf 1` to `Shelf 5`, top to bottom).
   * **5 Racks per Shelf** (`Rack 1` to `Rack 5`, left to right) — **25 racks total**.
2. **Rack Level (e.g., `4-1`):**
   * **5 Vertical Rack Shelves** (`A` to `E`, top to bottom).
   * **5 Depth Positions** (`1` to `5`, from `1 = inwards` at the back to `5 = outwards` at the front) — **25 box slots per rack**.
3. **Box Level (e.g., `4-1-A1`):**
   * Coordinate format: `<Shelf>-<Rack>-<RackShelf><Depth>` (e.g., `4-1-A1`).
   * Metadata: Box title/description (e.g., `Orly cell lines 10/23`), box style/color (e.g., `Plastic Box`, `Pink box`), and grid dimensions (**`9×9`** = 81 slots `A1–I9`, or **`10×10`** = 100 slots `A1–J10`).
4. **Vial / Tube Level (4 fields per well + color coding):**
   * **Sample / Cell Line Name** (e.g., `mCherry`, `HEK293 Trex PEX19 KO p.33`, `HT29`, `Vero`, `U2OS`, `A549`, `HCT 116`, `MCF7 p.11`, `MDA MB 231 P8`, `293T 17`, `siRNA aliquots`).
   * **Freezing Date** (validated `YYYY-MM-DD` / `DD/MM/YYYY` format to prevent formatting errors).
   * **Growth Media / Buffer** (optional text field).
   * **Freezing Person** (e.g., `Orly`, `Keren`).
   * **Automatic Color Coding:** Vials are color-coded by sample/cell line name for rapid visual scanning.

## Core Features (Version 1)
* **Interactive 3D Freezer Navigation:**
  * **Freezer View:** Click the `Sterling -80` freezer door to swing it open in 3D and inspect all 5 shelves and 25 racks with occupancy indicators.
  * **Rack Drawer View:** Click any rack (e.g., `4-1`) to slide it out in 3D, revealing the 5×5 matrix (`A–E` × `1–5` inwards-to-outwards) of box slots.
  * **Cryobox Interior View:** Click an occupied box to lift its lid and display its `9×9` or `10×10` grid of color-coded vials, or click an empty slot to create a new `9×9` or `10×10` box.
* **Vial Inspection, Editing & Bulk Fill:**
  * Click any well to view or edit the 4 sample fields in a side panel, or select multiple wells (e.g., an entire row) to batch-populate identical replicates at once.
* **Global Sample Search & 3D Highlight:**
  * Search by cell line/sample name (e.g., `PEX19`, `U2OS`, `siRNA`) or researcher name (`Orly`, `Keren`) to highlight matching racks, boxes, and exact vial coordinates.
* **Persistent Storage & Pre-loaded Lab Demo Data:**
  * Stores all inventory data locally in a SQLite database (auto-initialized on first run) pre-populated with realistic sample boxes (`4-1-A1` 9×9 cell line box, `4-1-A2` 10×10 mammalian Pink box, and `4-2-A1` to `4-2-A5` siRNA aliquot boxes).

## Project Structure
```text
sterling-80-freezer/
├── app.py                 # Flask server, REST API endpoints, and SQLite initialization
├── database.py            # SQLite schema, seed data, and CRUD/search helpers
├── requirements.txt       # Python dependencies (flask, pytest)
├── test_app.py            # Automated pytest suite for API and inventory logic
├── README.md              # Project specification and setup guide
└── templates/
    └── index.html         # Interactive 3D CSS/JS freezer, rack, and box UI
```

## How to Run
1. Clone this repository and open a terminal in the project root folder:
   ```bash
   git clone <your-repo-url>
   cd -80_Freezer
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Start the web application:
   ```bash
   python app.py
   ```
   Open `http://127.0.0.1:5000` in your browser (or it will open automatically).
4. **Sign in (Authentication & Roles):**
   When running locally for the first time, a default admin account is created automatically:
   - **Username:** `admin`
   - **Password:** `admin123`

   *(In production on PythonAnywhere, override these with the `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `SECRET_KEY` environment variables.)*

   New lab members can also register via **Create an account** on the login screen. Self-registered accounts start as **`viewer`** (read-only) until an **`admin`** promotes them to **`editor`** or resets their password from the **Users** panel.
5. Run automated tests:
   ```bash
   python -m pytest
   ```