import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/ui/swiftui/prism_colors.dart';
import 'package:prism_agent/ui/swiftui/prism_metrics.dart';
import 'package:prism_agent/ui/swiftui/prism_modifiers.dart';
import 'package:prism_agent/ui/swiftui/prism_stack.dart';
import 'package:prism_agent/ui/swiftui/prism_text.dart';

Widget _host(Widget child) {
  return MaterialApp(
    home: Scaffold(body: Center(child: child)),
  );
}

void main() {
  group('palette', () {
    test('dark tone matches PrismThemePalette', () {
      // PrismAppearance.swift:83–108.
      expect(PrismColors.background, const Color(0xFF101112));
      expect(PrismColors.chrome, const Color(0xFF191A1B));
      expect(PrismColors.sidebar, const Color(0xFF151617));
      expect(PrismColors.surface, const Color(0xFF1B1D1F));
      expect(PrismColors.surfaceRaised, const Color(0xFF222426));
      expect(PrismColors.composerSurface, const Color(0xFF141516));
      expect(PrismColors.line, const Color(0xFF2A2C2F));
      expect(PrismColors.muted, const Color(0xFFA1A29F));
      // AA contrast fix over the reference: #777976 is 3.85:1 on `surface`.
      expect(PrismColors.dim, const Color(0xFF8A8C88));
      expect(PrismColors.text, const Color(0xFFF0F0ED));
      expect(PrismColors.textStrong, const Color(0xFFF5F5F2));
      expect(PrismColors.subtleFill, const Color(0xFF2B2D2F));
      expect(PrismColors.onAccent, const Color(0xFF101112));
      expect(PrismColors.success, const Color(0xFF73C78C));
      expect(PrismColors.danger, const Color(0xFFE67A6B));
      expect(PrismColors.overlayShadow, const Color(0x8C000000));
      expect(PrismColors.neutralAccent, const Color(0xFFD6D6D6));
    });

    test('Color(hex:) accepts six and eight digits', () {
      expect(prismColorFromHex('#101112'), PrismColors.background);
      expect(prismColorFromHex('101112'), PrismColors.background);
      expect(prismColorFromHex('#0000008C'), const Color(0x8C000000));
      expect(
        prismColorFromHex('nope', fallback: PrismColors.danger),
        PrismColors.danger,
      );
    });
  });

  group('metrics', () {
    test('chrome numbers are the ones in Views.swift', () {
      expect(PrismMetrics.sidebarWidth, 268); // Views.swift:721
      expect(PrismMetrics.sidebarBrandHeight, 66); // Views.swift:609
      expect(PrismMetrics.headerHeight, 72); // Views.swift:1082
      expect(PrismMetrics.sidebarNewChatHeight, 36); // Views.swift:619
      expect(PrismMetrics.sidebarNewChatRadius, 7); // Views.swift:620
      expect(PrismMetrics.sidebarSearchHeight, 33); // Views.swift:643
      expect(PrismMetrics.sidebarSearchRadius, 6); // Views.swift:644
      expect(PrismMetrics.composerRadius, 8); // Views.swift:2732
      expect(PrismMetrics.composerSendSize, 22); // Views.swift:2577
      expect(PrismMetrics.messageBlockRadius, 8); // Views.swift:1791
      expect(PrismMetrics.transcriptHorizontalPadding, 24); // Views.swift:27
      expect(PrismMetrics.transcriptVerticalPadding, 28); // Views.swift:1206
      expect(PrismMetrics.composerHorizontalPadding, 22); // Views.swift:2725
    });

    test('empty wordmark follows the reference formula and clamps', () {
      expect(PrismMetrics.emptyTitleSize(1012), closeTo(58.696, 0.001));
      expect(PrismMetrics.emptyTitleTracking(1012), closeTo(9.4116, 0.001));
      expect(PrismMetrics.emptyTitleSize(100), 40);
      expect(PrismMetrics.emptyTitleSize(4000), 88);
      expect(PrismMetrics.emptyTitleTracking(100), 6);
      expect(PrismMetrics.emptyTitleTracking(4000), 14);
    });
  });

  group('PrismText', () {
    testWidgets('uses the system font by default', (tester) async {
      await tester.pumpWidget(
        _host(
          PrismText(
            'Prism',
            size: 14,
            weight: FontWeight.w600,
            letterSpacing: -0.25,
            color: PrismColors.muted,
          ),
        ),
      );
      final text = tester.widget<Text>(find.text('Prism'));
      expect(text.style?.fontSize, 14);
      expect(text.style?.fontWeight, FontWeight.w600);
      expect(text.style?.letterSpacing, -0.25);
      expect(text.style?.color, PrismColors.muted);
      expect(text.style?.fontFamily, isNull);
    });

    testWidgets('switches to SF Mono for monospaced copy', (tester) async {
      await tester.pumpWidget(
        _host(const PrismText('12:30', size: 9, monospaced: true)),
      );
      final text = tester.widget<Text>(find.text('12:30'));
      expect(text.style?.fontFamily, 'SF Mono');
      expect(text.style?.fontSize, 9);
    });
  });

  group('Prism stacks', () {
    testWidgets('HStack forwards spacing and alignment', (tester) async {
      await tester.pumpWidget(
        _host(
          const PrismHStack(
            alignment: PrismVerticalAlignment.top,
            spacing: 11,
            children: [SizedBox(width: 8), SizedBox(width: 8)],
          ),
        ),
      );
      final row = tester.widget<Row>(find.byType(Row));
      expect(row.spacing, 11);
      expect(row.crossAxisAlignment, CrossAxisAlignment.start);
    });

    testWidgets('VStack forwards spacing and alignment', (tester) async {
      await tester.pumpWidget(
        _host(
          const PrismVStack(
            alignment: PrismHorizontalAlignment.leading,
            spacing: 3,
            children: [SizedBox(height: 8), SizedBox(height: 8)],
          ),
        ),
      );
      final column = tester.widget<Column>(find.byType(Column));
      expect(column.spacing, 3);
      expect(column.crossAxisAlignment, CrossAxisAlignment.start);
    });

    testWidgets('Spacer takes the free space in a row', (tester) async {
      await tester.pumpWidget(
        _host(
          SizedBox(
            width: 100,
            child: Row(
              children: const [
                SizedBox(width: 10),
                PrismSpacer(),
                SizedBox(width: 10),
              ],
            ),
          ),
        ),
      );
      expect(tester.getSize(find.byType(PrismSpacer)).width, 80);
    });
  });

  group('Prism modifiers', () {
    testWidgets('padding resolves the Swift edge shorthand', (tester) async {
      await tester.pumpWidget(
        _host(
          KeyedSubtree(
            key: const Key('padded'),
            child: const SizedBox().prismPadding(
              horizontal: 12,
              top: 6,
              bottom: 5,
            ),
          ),
        ),
      );
      final padding = tester.widget<Padding>(
        find
            .descendant(
              of: find.byKey(const Key('padded')),
              matching: find.byType(Padding),
            )
            .first,
      );
      expect(padding.padding, const EdgeInsets.fromLTRB(12, 6, 12, 5));
    });

    testWidgets('background and border keep the radius', (tester) async {
      await tester.pumpWidget(
        _host(
          KeyedSubtree(
            key: const Key('decorated'),
            child: const SizedBox(width: 40, height: 40)
                .prismBackground(
                  color: PrismColors.surface,
                  radius: 6,
                  stroke: BorderSide(color: PrismColors.line),
                )
                .prismBorder(color: Colors.white, radius: 6),
          ),
        ),
      );
      final boxes = tester.widgetList<DecoratedBox>(
        find.descendant(
          of: find.byKey(const Key('decorated')),
          matching: find.byType(DecoratedBox),
        ),
      );
      final background = boxes.last.decoration as BoxDecoration;
      expect(background.color, PrismColors.surface);
      expect((background.borderRadius! as BorderRadius).topLeft.x, 6);
      expect(background.border, Border.all(color: PrismColors.line));
      final border = boxes.first.decoration as BoxDecoration;
      expect(border.border, Border.all(color: Colors.white));
    });

    testWidgets('opacity wraps without changing layout', (tester) async {
      await tester.pumpWidget(
        _host(
          KeyedSubtree(
            key: const Key('faded'),
            child: const SizedBox(width: 20, height: 20).prismOpacity(0.55),
          ),
        ),
      );
      final opacity = tester.widget<Opacity>(
        find.descendant(
          of: find.byKey(const Key('faded')),
          matching: find.byType(Opacity),
        ),
      );
      expect(opacity.opacity, 0.55);
      expect(
        tester.getSize(find.byKey(const Key('faded'))),
        const Size(20, 20),
      );
    });
  });
}
