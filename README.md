# Fusion Pocket Dash

A black-and-white telemetry dashboard for Lapis. Built around a 2013 Ford Fusion 1.6L EcoBoost and a Vgate iCar Pro BLE 4.0. The physical light strip shows boost, vacuum, or the active reading at a glance.

![Animated Boost + RPM preview, switching between boost and vacuum](docs/boost-demo.gif)

## GUI tour

![Seven native Lapis screens plus the vacuum state, using simulated data](docs/gui-gallery.png)

| Screen | What you get |
|---|---|
| [Boost / Vacuum](docs/screens/boost.png) | Relative manifold pressure and RPM. [Vacuum state](docs/screens/vacuum.png). |
| [Engine Load](docs/screens/load.png) | Calculated load and coolant temperature. |
| [Spark Advance](docs/screens/spark.png) | Ignition timing in degrees. |
| [Air / O₂](docs/screens/air-o2.png) | Throttle position and rear oxygen sensor voltage. |
| [Fuel Trim](docs/screens/fuel-trim.png) | Short- and long-term fuel trims, side by side. |
| [Temps / Volts](docs/screens/temps-volts.png) | Intake air temperature and control module voltage. |
| [Trip Report](docs/screens/report.png) | Peak coolant, peak boost, engine-light status, and the prompt to read the summary aloud. |

All previews are rendered at the native 400×240 resolution with simulated readings.

## Try it without a car

On Lapis, from this repository:

    python3 pocket.py --demo --mute

Keep the process running. If the app isn’t already in front, open **Fusion Pocket Dash** in the Lapis app switcher. The native UI uses the Lapis 400×240 app-window service, fingerprint gestures, and the app-scoped light strip. Run it on a firmware version that exposes those APIs and has Python with `dbus_fast` available.

| To… | Do this |
|---|---|
| See the next gauge | Swipe right on the fingerprint sensor |
| Go back one gauge | Swipe left |
| Jump from Boost to the trip report | Swipe left from the first page |
| Change °F / °C | Press A on any gauge page |
| Hear the report | While parked, press A on the **Trip Report** page if voice is installed |
| Toggle short sound effects | Hold a finger on the fingerprint sensor |

The home screen leads with **boost or vacuum + RPM**. On the light strip, teal is boost and indigo is vacuum; the bar length shows magnitude. On temperature pages the strip goes from yellow to orange to red as the reading rises. Those colors are visualization, not factory warning thresholds.

A separate browser preview is available with `python3 server.py` at http://localhost:8787. It uses the original web layout; the screenshots above show the native screen.

## Connect your own car

**Tested OBD-II adapter:** [Vgate iCar Pro Bluetooth 4.0 (BLE) — Amazon US](https://www.amazon.com/dp/B06XGB4873) · [Vgate product specs](https://www.vgatemall.com/products-detail/i-9/). Choose **Bluetooth 4.0 (BLE)**, not the similarly named Wi-Fi or Bluetooth 3.0 variants.

1. Park, connect your **Vgate iCar Pro BLE 4.0**, and turn the ignition to ON. Close other OBD phone apps so they don’t claim the adapter connection.
2. Run `bluetoothctl --timeout 8 scan le`. Identify **your own** adapter (on the tested unit, the name was `IOS-Vlink`). Don’t connect based on a name alone in a shared space.
3. In one terminal, start the reader with your adapter’s address substituted below:

       python3 server.py --port 8788 --address AA:BB:CC:DD:EE:FF

4. In another terminal, start the native dashboard:

       python3 pocket.py --port 8788 --mute

The reader uses standard read-only OBD-II requests. It does not clear codes or change ECU settings. Only the listed Ford and adapter combination has been tried here; supported readings vary by vehicle and adapter. Live mode never substitutes demo readings. A reading that expires shows dashes. Boost is derived from MAP minus BARO; idle vacuum was verified on the test car.

## Trip report and optional speech

The report summarizes readings captured while the app process was running: peak coolant temperature, observed positive boost, and the engine computer’s lamp status and stored-code count if available. It can flag sustained coolant and voltage outliers, but it is **not a health certification or a substitute for factory warnings**. Missing data is not proof that the car is healthy. The report does not automatically speak when the connection drops.

For English speech, install Piper and put the [Lessac medium voice model and its matching JSON config](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium) under `voices/`. Playback uses GStreamer and the Lapis PipeWire output. The model is not bundled; see its model card for terms.

## Development

    python3 -m unittest discover -s . -q

See [the Fusion research notes](research-2013-fusion.md) for reference material and unverified Ford-specific candidates. The project collects no VIN and does not persist trip logs.
