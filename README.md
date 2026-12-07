<div align="center">

# DPR Sentinel

**An officer’s workbench for reviewing highway Detailed Project Reports**

[Take the product tour](#product-tour) · [Follow a review](#review-workflow) · [Explore the architecture](#architecture) · [See what was tested](#verification)

</div>

![DPR Sentinel case study. At chainage 2+000 on the left carriageway, bridge BR-CHANGED has a 10 m deck width in the schedule and 9 m in the drawing. Both sources are cited in a pending Advisory finding.](docs/images/readme/deck-width.svg)

## One bridge, two widths

Which width should the officer use? **The documents alone establish that they disagree.** In this synthetic case, the schedule and drawing identify the same alignment, carriageway, station, structure and parameter. DPR Sentinel compares the values under an approved exact-equality rule and opens a finding. The officer can inspect both page regions before recording a decision.

A second case shows why the units matter. A schedule value of **120 cm** agrees with a drawing value of **1.20 m** after conversion. A third case has two plausible drawing callouts. Both stay attached to the observation for review.

## Product tour

All five screenshots come from the running application using generated schedule and drawing PDFs. The bridge names, measurements and findings in this tour belong to the synthetic project.

### 1. Sign in and choose a project

A named account opens a picker of projects the user can access. Roles apply within each project, so the same person can review findings on one submission and have different responsibilities on another.

![DPR Sentinel sign-in screen with empty username and password fields.](docs/images/readme/01-login.png)

### 2. Triage findings on the dashboard

The **Officer review queue** brings together pending findings from completed runs across the project’s revisions. Each card gives the officer a reason to open it. In the screenshot, BR-AMBIGUOUS has several possible comparators, while BR-CHANGED has an identified pair with different widths. **Review finding** opens the relevant revision, run and observation.

![Project dashboard showing pending Advisory findings, including an ambiguous bridge match and a deck-width mismatch.](docs/images/readme/02-dashboard.png)

### 3. Trace a structure through the Knowledge Graph

Choose **BR-CHANGED** in the structure selector. Its neighborhood brings the structure, schedule row, drawing and observation into one view. Select the observation to inspect its status, open a cited PDF region or move directly into officer review. The graph and review panel use the same observation ID.

![Knowledge Graph focused on BR-CHANGED with four visible nodes and a selection inspector for its pending width observation.](docs/images/readme/03-knowledge-graph.png)

### 4. Find an interval on the Chainage Strip

*Chainage* is distance along a road alignment. Select the alignment and carriageway to keep locations on different roads or sides distinct. On the right carriageway below, the bar spans **1+000 to 1+250**. The separate station equation records a change from **1+250 back** to **1+300 ahead**. Its source is available for inspection while its mapped position remains unresolved.

![Chainage Strip for the right carriageway of NH-1, showing a 250 m interval and an unresolved station equation.](docs/images/readme/04-chainage-strip.png)

### 5. Inspect the sources and record a decision

The **Observation Detail & Officer Decision** panel returns to the 10 m and 9 m values. Each **Open** control leads to the relevant page of the schedule or drawing. The screenshot captures the finding while it is pending. A reviewer can **confirm**, **amend** or **dismiss** it with a rationale. The history retains the original finding and the reviewer’s action.

![Officer review panel showing the two deck widths, links to both source PDFs, the decision selector and rationale field.](docs/images/readme/05-officer-review.png)

## Review workflow

```mermaid
flowchart TD
    A["Create a project revision"] --> B["Add PDFs by role and choose page scope"]
    B --> C["Seal the manifest and extract evidence"]
    C --> D{"Readable, localized evidence?"}
    D -->|Yes| E["Match engineering identities and normalize units"]
    D -->|Uncertain| F["Flag the page for officer inspection"]
    E --> G["Run checks with pinned facts and approved rules"]
    G --> H["Inspect agreements, discrepancies and ambiguous matches"]
    H --> I["Confirm, amend or dismiss with a reason"]
    I --> J["Export the reviewed PDF snapshot"]
```

| Task | Where to work | What to look for |
| --- | --- | --- |
| Prepare a submission | **Evidence & Facts** | Add a schedule, report, drawing, estimate or bill of quantities (BOQ). Select specific pages when appropriate. Check the inventory before **Seal and extract**. |
| Verify an extracted value | **Evidence & Facts** | Open the highlighted region in PDF.js. Inspect page coverage and review flags. A cited correction appends a fact version. |
| Check geometry or completeness | **Regulatory Library** and **Observations & Impact** | A curator verifies a clause against an edition and approves the rule. The analysis run pins the applicable version. Missing or conflicting inputs remain visible. |
| Reconcile quantities and costs | **Observations & Impact** | Trace quantities and rates to their sources. Priced exposure uses the approved basis. Missing rates remain unpriced and potential duplicates are flagged together. |
| Compare two submissions | **Revision Diff** | Open the base and target evidence side by side. The comparison distinguishes a changed engineering value from a measurement that moved to another page. |
| Hand over a decision | **Observations & Impact** | Choose a draft or reviewed PDF export. The report captures its scope, citations and review history at the time of the request. |

### Who does what?

| Project role | Responsibility |
| --- | --- |
| **Owner** | Manage project access, assign roles and prepare revisions. |
| **Analyst** | Organize submissions, add documents, seal revisions and request analysis. |
| **Regulatory curator** | Register authorized editions, verify clause passages and approve versioned rules. |
| **Reviewer** | Inspect cited findings, append evidence-backed corrections and record decisions with reasons. |

## Architecture

```mermaid
flowchart LR
    UI["React officer workbench<br/>PDF.js and Cytoscape"] --> API["FastAPI"]
    API --> PG[("PostgreSQL<br/>projects, manifests, jobs and reviews")]
    API --> SRC[("Private PDF storage<br/>SHA-256 addressed originals")]
    WK["Extraction and analysis worker"] -->|"reads originals"| SRC
    WK -->|"claims jobs and stores results"| PG
    API --> NEO[("Neo4j<br/>graph projection")]
    API --> QD[("Qdrant<br/>clause search candidates")]
    PG -->|"frozen export snapshot"| PDF["Worker renders PDF with ReportLab"]
```

PostgreSQL holds the authoritative evidence and review state. Neo4j and Qdrant provide rebuildable views. A search result helps the curator find a clause. Its applicability comes from the cited edition, effective dates and approved rule version.

| Layer | Technology | Role in the workbench |
| --- | --- | --- |
| Interface | React, TypeScript, Tailwind CSS, Vite | Project navigation, review queues and role-aware controls |
| Evidence and diagrams | PDF.js, Cytoscape.js | Highlight page regions and navigate cited graph relationships |
| Extraction | PyMuPDF, Tesseract OCR, Docling | Read PDF text and geometry, recognize raster regions and recover supported layouts and tables |
| API and processing | FastAPI, Python, PostgreSQL | Authorize project access, schedule durable jobs and run deterministic comparisons |
| Graph and retrieval | Neo4j, Qdrant | Explore structure neighborhoods and retrieve candidate clauses |
| Reporting | ReportLab | Render a PDF from the saved review snapshot |

## Verification

| Check | Verified result |
| --- | --- |
| Comparison logic | All **10 comparison unit tests passed** in the proposal verification run. The suite exercises unit conversion, incompatible dimensions, ambiguous candidates and incomplete context. |
| Graph and browser tour | The synthetic target revision returned **28 nodes and 33 edges** with a current graph projection. Chrome displayed all five views shown above and returned to sign-in after logout. |
| Evidence extraction | An earlier four-page synthetic test yielded three extracted pages and one obscured dimension requiring review. Browser checks covered rotated pages, scans and highlights at two zoom levels. |
| Revision comparison | A fixture moved **8 m** to another page and expressed it as **800 cm**. The page move was recorded and the observation persisted. |
| Decisions and exports | Browser tests exercised confirm, amend and dismiss with reviewer history. A later decision left an earlier reviewed PDF byte-for-byte intact. |

These are functional checks on labeled synthetic cases. Accuracy on an expert-labeled DPR corpus and sustained-load performance remain unmeasured. Engineering conclusions require applicable approved rules. A financial estimate also needs a documented pricing basis.

## Repository guide

| Start here | Contents |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md) | Review scope and acceptance criteria |
| [Architecture](docs/ARCHITECTURE.md) · [Data schema](docs/DATA_SCHEMA.md) · [API contract](docs/API_CONTRACT.md) | Service responsibilities, evidence relationships and endpoint contracts |
| [Frontend](frontend/src/) · [Backend](backend/sentinel/) · [Migrations](backend/migrations/) | Workbench components, processing code and schema history |
| [Migrations](backend/migrations/) · [Comparison tests](backend/smoke_m3_unit.py) · [Linked-view fixtures](backend/smoke_m5.py) | Reproducible checks and the generated inputs behind the tour |
| [Screenshot gallery](docs/images/readme/) | Full-resolution application captures and the illustrated bridge example |
