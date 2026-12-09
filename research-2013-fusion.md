# 2013 Ford Fusion · 1.6L EcoBoost · OBD research (pre-delivery)

Owner confirmed the 1.6L EcoBoost. Transmission and recall status are not yet known.

## 1.6L priorities

- Check [Ford recall status privately by VIN](https://www.ford.com/support/recalls/) for [17S09](https://www.ford.com/support/campaign-details/17s09/) / [NHTSA 17V209](https://static.nhtsa.gov/odi/rcl/2017/RCMN-17V209-1124.pdf). Applies to certain vehicles only. A normal ECT reading does not verify coolant level, exclude localized overheating, or establish recall completion. Do not use an added gauge in place of factory warnings.
- Make cooling and warm-up the first report: log ECT with RPM, time and load; compare similar cold starts rather than treating one temperature as a diagnosis. Corrected cylinder-head temperature is a Ford-specific candidate, not yet verified for this PCM.
- On warm closed-loop operation, compare fuel trims and use pending/confirmed DTCs and freeze frame for context. Ford-specific misfire and transmission temperature are separate verification tasks; verify automatic versus manual before testing the latter.

## Evidence tiers

- **Your car:** AL319 displayed coolant temperature and RPM. No Vgate or Lapis live test yet.
- **Same-model-year evidence:** [OBDb Fusion 2013](https://github.com/OBDb/Ford-Fusion/tree/main/tests/test_cases/2013) and [Fusion Hybrid 2013](https://github.com/OBDb/Ford-Fusion-Hybrid/tree/main/tests/test_cases/2013). These are community records, not a census of configurations, and do not certify the Vgate path.
- **Adapter:** [Vgate iCar Pro BLE 4.0](https://www.vgatemall.com/products-detail/i-9/) supports ISO 15765-4 CAN and standard OBD-II reads. This alone does not guarantee access to Ford-specific modules.
- **Interpretation:** [Ford 2013 gasoline OBD system overview](https://www.fordservicecontent.com/ford_content/catalog/motorcraft/OBDSM1300.pdf) is a model-year family document. It is not a vehicle-specific parts diagnosis or live PID support list.

## Priority on delivery

1. Identify just the user's Vgate. Test standard coolant and RPM. Preserve ECU attribution when multiple modules respond; this matters for the Hybrid records. Do not merge anonymous replies across modules. A bitmap is evidence of advertised support, not of accurate live values.
2. For an engine-health snapshot: standard fuel-system/closed-loop status, STFT and LTFT bank 1, ECT, load, speed and optionally time since start. Same-year gasoline and Hybrid records both list them. Compare warm closed-loop samples under like conditions, not a single transient. Parking is not inferred merely from speed zero.
3. Read confirmed/pending DTCs, readiness status and freeze frame where present. Keep missing/unsupported separate from an explicit empty result. Never send clear codes, write commands, maintenance resets, or module programming. Mode 06 results are an optional follow-up after verifying monitor IDs, units, and test completion; not a live per-cylinder stream.
4. Ford-specific candidates are a separate, opt-in verification step: same-year gasoline records include response fixtures for corrected cylinder head temperature, latest-cycle misfire events, and transmission oil temperature. The Hybrid records list battery temperature, state of charge and selected module-voltage signals, not proof of battery health. Verify powertrain, adapter access, source ECU, scaling and a trusted reference before showing any. No enhanced queries are added to the current polling app.

## Local prep

    python3 fusion-dash/obd_capabilities.py 00 '41 00 00 00 00 01'

The decoder is offline, accepts header-free payloads for a known source, and rejects conflicting bitmaps. If a product ever ships OBDb data, see the repositories' README notice and contact them before launch; this note only references their evidence.
