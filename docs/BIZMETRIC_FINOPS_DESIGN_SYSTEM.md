# Bizmetric FinOps Design System (U6.1 foundation)

Single theme source: `frontend/tailwind.config.ts` (Tailwind) + `frontend/src/app/globals.css`. No second component library is introduced.

## Colour tokens
| Token | Value | Use |
|---|---|---|
| `bm-orange` | `#F06828` (sampled from `public/bizmetric-logo.png`; brief proposed `#F36B21`) | brand mark, primary brand accents |
| `bm-teal` | `#00A888` (logo; brief proposed `#00A98F`) | brand mark, selected-connection border |
| `bm-deep` | `#005A60` | dark brand surfaces |
| `brand-600` | `#2563EB` | ordinary operational interactions |
| `accent-purple` | `#7C3AED` | AI functionality only |
| `navy-900/500`, `background`, `surface`, `slate-200` | `#0F172A`, `#64748B`, `#F8FAFC`, `#FFFFFF`, `#E2E8F0` | text, page, card, border |
| `accent-emerald/amber/rose` | `#16A34A`, `#D97706`, `#DC2626` | success / warning / critical |

Logo colours were measured in Chrome by sampling the PNG (8-level quantisation, so ±7 per channel).

## Scale
Page heading 24-30px, section 18-22px, KPI 26-34px, card title 13-15px, body 13-14px, metadata 12-13px; card radius 12-16px; card gap ~16px; section gap ~24px. Monospace only for identifiers, logs, code and audit values.

## Applied in U6.1
- Connection cards: compact `p-4`, selected card uses a teal border (`border-teal-500`), grid 1 / 2 (md) / 3 (xl) / 4 (2xl) columns.
- Monitoring header: one heading + scope name; description and redundant badges removed.
- Home view and `LandingView` retired.

## Not yet implemented (later subphases)
`MetricValue`, `DataAvailabilityIndicator`, `DashboardSkeleton`, `AIAnalysisHero`, `ResourceHierarchyTree`, charts, etc. are planned for U6.2-U6.4 and do not exist yet.
