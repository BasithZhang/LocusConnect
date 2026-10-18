# Independent audit of the executed Phase 3 study

**Result: PASS.** This audit independently reconstructed the saved research outputs from the raw evidence. It did not import `backend.model`, `backend.evaluation`, `backend.fixtures`, or `checks/verify-study.py`, and did not treat engineering tests as research observations. The immutable run files were read without modification.

- Run: `4f383311-bd33-48cf-a7cd-5b2ddcb3b358`
- Execution: `2026-10-18T09:32:55.216392Z` to `2026-10-18T09:35:05.640080Z`
- Frozen implementation commit: `426eda2817c146913869ed21492ed6ae0ece1888`
- Recorded source inventory SHA-256: `afa0f7f3aea2bb567428c2e3837707f6ba68f036aa1226a87c32a91f2983ce81`
- Fixture SHA-256: `fa84e8e65dc22b00be51d310c0535ab0ebe184cf657c5279ac10dc1a101e5f9f`
- Browser evidence: Chromium `154.0.8037.57`, headless, desktop viewport `1440 × 1000`; matching run ID and no recorded page errors.

## Independently reconstructed results

| Measurement | Recomputed result |
|---|---:|
| Executed cases | 20: 10 Normal, 10 Congested |
| Confusion matrix | TP 10, TN 10, FP 0, FN 0 |
| Classification accuracy | 20/20 = 100% |
| Recall | 10/10 = 100% |
| False-alert rate | 0/10 = 0% |
| Density MAE | 0.0023662551440329217 participants/m² |
| Density denominator | 540 zone-frame pairs |
| Noise-free reference mismatches | 0 across 18 cases |
| Clean threshold-crossing denominator | 10 |
| Visible-render acknowledgements within 2 s | 10/10 = 100% |
| Late / missing alerts | 0 / 0 |
| Matched latency samples | 10 |
| Mean / maximum matched latency | 0.30235569960000247 s / 0.3607715709999866 s |
| Classification / latency targets | Both attained for this controlled run |

Every value agrees with `metrics.json`; all 20 case rows and all 10 crossing rows agree with the independent reconstruction.

## Checks performed

1. **Raw evidence and actual execution:** audited all 620 JSONL records: 180 received source frames, 260 successful WebSocket publications, and 180 unique frame/revision acknowledgements. Every case contains frames 0–8 at declared 0.5 s sample intervals, exactly five expected tag identities, and its own source session. Manifest executed IDs match the actual ordered frames, rather than only the planned catalog.
2. **Independent geometry and truth:** counted clean and observed points directly with the half-open room and zone boundaries. Independently derived integer congestion cutoffs are A ≥3, B ≥4, C ≥2 for strict density >0.10. All authored clean occupancy/outside references, final CSV references, observed fog counts/densities/threshold states, and full transition histories match. Every density error used the known clean coordinates; no measured observation was replaced by a reference value.
3. **Perturbation integrity:** independently replayed the declared local seeded Gaussian and uniform draws and matched every observed coordinate and delay. Clean coordinates remain identical to the copied original fixtures. Actual receipt times follow source times and the declared injected delay; processing follows receipt. The 18 delayed frames show actual source-to-receipt intervals of approximately 0.120323–0.334982 s.
4. **Actual source cadence:** across 160 within-case source intervals, minimum/mean/maximum were 0.498060603 / 0.500088518 / 0.501636397 s. Receipt intervals vary with the deliberately injected delay; timing was not inferred from nominal simulation elapsed values.
5. **Causal published-snapshot evidence:** every token is unique and belongs to the selected viewer. Every publication matches a processed source frame, session, instance, and revision (including the documented final pause revision). Its active zones and latest active onset IDs were independently derived from observed transition histories. Every acknowledgement matches a prior successful publication, all identity/token/zone/event fields, and server-clock order. No duplicate token or duplicate frame/revision improved credit.
6. **All-crossing latency:** independently enumerated all clean not-exceeded → exceeded transitions, including exact-boundary crossings, and confirmed all ten declared windows. Matched the earliest observed onset within each window one-to-one, then its earliest valid acknowledgement. Each latency is the ACK's server monotonic receipt minus the corresponding clean crossing frame's actual backend monotonic receipt. Source clocks, browser clocks, and injected transmission delay were not subtracted from this origin. Missing/late outcomes remain in the denominator.
7. **Historical-onset protection:** C09 has an earlier observed A onset at frame 6, cleared at frame 7. Its known clean frame-8 crossing correctly receives credit only for the new frame-8 onset (`…:4`), not the earlier historical onset (`…:2`). The saved early/preexisting ID is retained as evidence.
8. **Integrity and traceability:** all five manifest artifact hashes match the actual files. Copied fixtures are byte-for-byte identical to the frozen original. Fixture and catalog hashes also match the frozen commit. All nine backend/frontend source-file hashes match both the current disk and commit `426eda2`; their aggregate hash matches the manifest. `run.json` agrees with the separate manifest/case/crossing/metric artifacts. The manifest honestly records `git_dirty: true`; the source inventory itself exactly matches the frozen implementation commit.

## Interpretation and limits

This is a separate read-only audit of the completed browser study, not a second browser execution. The raw records prove the consistency of the recorded publication/ACK protocol and its server-clock calculations. The reviewed frontend requires an accepted WebSocket snapshot, actual DOM updates, two animation-frame callbacks, the same current frame/token/socket/viewer, a visible Live document, and the alert panel fully in the viewport. The accompanying real-browser report records that workflow. Neither JSON records nor this protocol certify physical display paint or human perception.

Results apply to one controlled desktop Chromium run with twenty frozen synthetic cases and ten clean crossings. Mobile screenshots are interface checks, not an additional mobile latency study. These results do not validate physical UWB positioning accuracy, statistical performance for arbitrary crowds, or real-world crowd safety.
