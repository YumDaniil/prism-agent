/// The interface zoom the reference calls «масштаб интерфейса».
///
/// macOS reference: `PrismInterfaceScale` in `App.swift:291–304` — 80…150 % in
/// 10 % steps, stored under `prism.interfaceScale`. The Flutter client keeps
/// the same numbers and the same rounding rule so a value restored from a Mac
/// profile means the same size here.
abstract final class PrismInterfaceScale {
  static const double minimum = 0.8;
  static const double maximum = 1.5;
  static const double step = 0.1;
  static const double normal = 1.0;

  /// Snaps [value] to the nearest 5 % and clamps it to the supported range.
  ///
  /// The menu steps by [step] (10 %, like the reference's `zoomIn`/`zoomOut`),
  /// but the grid is 5 % so a 125 % value — the QA snapshot and a value from a
  /// finer-grained profile — survives instead of jumping to 130 %.
  ///
  /// `(value / grid).round() * grid` produces values such as
  /// `1.2000000000000002`; the final rounding to two decimals keeps the stored
  /// JSON and the displayed percentage clean (`125 %`, not `124.999… %`).
  static const double _grid = 0.05;

  static double normalized(double value) {
    if (value.isNaN || value.isInfinite) {
      return normal;
    }
    final stepped = (value / _grid).round() * _grid;
    final clamped = stepped.clamp(minimum, maximum);
    return double.parse(clamped.toStringAsFixed(2));
  }

  /// `125` for `1.25`, for a percentage readout and the golden test.
  static int percent(double value) => (normalized(value) * 100).round();

  static String label(double value) => '${percent(value)}%';
}
