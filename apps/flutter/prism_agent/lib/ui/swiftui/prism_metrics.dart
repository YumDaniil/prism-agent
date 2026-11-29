/// Every number the Flutter chrome reuses, taken from the SwiftUI reference.
///
/// Source of truth: `apps/macos/Sources/PrismMacOS/*.swift`. Each constant
/// names the file and line it was read from, so a reviewer can verify it
/// without a screenshot. Values that the Swift code computes (the empty-state
/// wordmark) are functions, not guesses.
///
/// This file is the only place where the port is allowed to hard-code a size.
/// Widgets must read [PrismMetrics] instead of repeating a literal.
abstract final class PrismMetrics {
  // ── Sidebar ────────────────────────────────────────────────────────────
  // Views.swift:721
  static const double sidebarWidth = 268;

  // Views.swift:609
  static const double sidebarBrandHeight = 66;

  // Views.swift:608
  static const double sidebarBrandHorizontalPadding = 17;

  // Views.swift:595
  static const double sidebarBrandSpacing = 10;

  // Views.swift:599
  static const double sidebarLogoSize = 30;

  // Views.swift:600 — the 12% accent fill at radius 8 belongs to the logo
  // tile, NOT to the "＋ Новый чат" button. That button uses surfaceRaised at
  // radius 7 with a white 11% stroke (Views.swift:620–621).
  static const double sidebarLogoRadius = 8;

  // Views.swift:600
  static const double sidebarLogoFillOpacity = 0.12;

  // Views.swift:602
  static const double sidebarBrandTitleSize = 14;

  // Views.swift:604
  static const double sidebarBrandSubtitleSize = 10;

  // Views.swift:601
  static const double sidebarBrandTextSpacing = 2;

  // Views.swift:619
  static const double sidebarNewChatHeight = 36;

  // Views.swift:618
  static const double sidebarNewChatHorizontalPadding = 10;

  // Views.swift:620
  static const double sidebarNewChatRadius = 7;

  // Views.swift:621 — `.stroke(Color.white.opacity(0.11))`
  static const double sidebarNewChatStrokeOpacity = 0.11;

  // Views.swift:612
  static const double sidebarNewChatSpacing = 8;

  // Views.swift:613
  static const double sidebarNewChatPlusSize = 16;

  // Views.swift:615
  static const double sidebarNewChatLabelSize = 11;

  // Views.swift:627
  static const double sidebarNewChatOuterPadding = 12;

  // Views.swift:628
  static const double sidebarNewChatBottomPadding = 12;

  // Views.swift:643
  static const double sidebarSearchHeight = 33;

  // Views.swift:644
  static const double sidebarSearchRadius = 6;

  // Views.swift:642
  static const double sidebarSearchHorizontalPadding = 9;

  // Views.swift:630
  static const double sidebarSearchSpacing = 7;

  // Views.swift:646
  static const double sidebarSearchOuterPadding = 12;

  // Views.swift:647
  static const double sidebarSearchBottomPadding = 14;

  // Views.swift:631
  static const double sidebarSearchIconSize = 10;

  // Views.swift:637
  static const double sidebarSearchTextSize = 10;

  // Views.swift:640
  static const double sidebarSearchShortcutSize = 9;

  // ── Message search hits (0.1.10.19) ─────────────────────────────────────
  // A hit row is a small two-line card: chat title + date on top, the matched
  // fragment below. Numbers stay inside the sidebar's 10/9 pt type scale.
  static const double sidebarSearchHitIconSize = 8.5;
  static const double sidebarSearchHitTitleSize = 9.5;
  static const double sidebarSearchHitSnippetSize = 10;
  static const double sidebarSearchHitDateSize = 8;
  static const double sidebarSearchHitHeaderSpacing = 5;
  static const double sidebarSearchHitTextSpacing = 3;
  static const double sidebarSearchHitHorizontalPadding = 9;
  static const double sidebarSearchHitVerticalPadding = 7;
  static const double sidebarSearchHitRadius = 6;

  // Views.swift:670
  static const double sidebarSectionHeaderHeight = 25;

  /// The chat panel floats over the workspace (0.1.11.7). Its section header
  /// carries a close button on the right; the extra room keeps it off the
  /// refresh control.
  static const double sidebarOverlayHeaderTrailing = 22;

  /// Dimming of the workspace behind the floating chat panel. Lighter than a
  /// modal barrier: the panel is a tool, the chat stays readable behind it.
  static const double sidebarOverlayBarrierAlpha = 0.28;

  // Views.swift:669
  static const double sidebarSectionHeaderHorizontalPadding = 16;

  // Views.swift:651
  static const double sidebarSectionHeaderTextSize = 9;

  // Views.swift:652
  static const double sidebarSectionHeaderTracking = 1.3;

  // Views.swift:763
  static const double sidebarGroupLabelSize = 8.5;

  // Views.swift:764
  static const double sidebarGroupLabelTracking = 1.1;

  // Views.swift:767
  static const double sidebarGroupLabelHorizontalPadding = 9;

  // Views.swift:768
  static const double sidebarGroupLabelTopPadding = 7;

  // Views.swift:769
  static const double sidebarGroupLabelBottomPadding = 2;

  // Views.swift:673
  static const double sidebarRowSpacing = 3;

  // Views.swift:698
  static const double sidebarListHorizontalPadding = 8;

  // Views.swift:699
  static const double sidebarListTopPadding = 4;

  // Views.swift:700
  static const double sidebarListBottomPadding = 10;

  // Views.swift:774
  static const double sidebarRowInnerSpacing = 9;

  // Views.swift:777
  static const double sidebarRowDotSize = 7;

  // Views.swift:778
  static const double sidebarRowDotTopPadding = 4;

  // Views.swift:779
  static const double sidebarRowTextSpacing = 4;

  // Views.swift:787
  static const double sidebarRowTitleSize = 11;

  // Views.swift:792
  static const double sidebarRowModeSize = 9;

  // Views.swift:797
  static const double sidebarRowHorizontalPadding = 9;

  // Views.swift:798
  static const double sidebarRowVerticalPadding = 8;

  // Views.swift:802
  static const double sidebarRowRadius = 6;

  // Views.swift:801
  static const double sidebarRowSelectedFillOpacity = 0.11;

  // Views.swift:806
  static const double sidebarRowSelectedStrokeOpacity = 0.13;

  // Views.swift:776 — unselected dot
  static const int sidebarRowIdleDot = 0xFF666865;

  // Views.swift:886
  static const double sidebarActionSpacing = 9;

  // Views.swift:887
  static const double sidebarActionIconSize = 11;

  // Views.swift:887
  static const double sidebarActionIconWidth = 14;

  // Views.swift:888
  static const double sidebarActionTextSize = 10.5;

  // Views.swift:892
  static const double sidebarActionHorizontalPadding = 9;

  // Views.swift:893
  static const double sidebarActionHeight = 32;

  // Views.swift:897
  static const double sidebarActionRadius = 6;

  // Views.swift:897
  static const double sidebarActionHoverOpacity = 0.11;

  // Views.swift:719
  static const double sidebarBottomPadding = 12;

  // Views.swift:704
  static const double sidebarBottomSpacing = 3;

  // ── Header ─────────────────────────────────────────────────────────────
  // Views.swift:1082
  static const double headerHeight = 72;

  // Views.swift:1081
  static const double headerHorizontalPadding = 22;

  // Views.swift:967
  static const double headerSpacing = 11;

  // Views.swift:972
  static const double headerToggleSize = 30;

  // Views.swift:970
  static const double headerToggleIconSize = 14;

  // Views.swift:979
  static const double headerTitleSpacing = 3;

  // Views.swift:981
  static const double headerTitleSize = 16;

  // Views.swift:982
  static const double headerTitleTracking = -0.25;

  // Views.swift:990
  static const double headerModeChipTextSize = 12;

  // Views.swift:985
  static const double headerModeChipSpacing = 6;

  // Views.swift:991
  static const double headerModeChipHorizontalPadding = 9;

  // Views.swift:992
  static const double headerModeChipHeight = 30;

  // Views.swift:993
  static const double headerModeChipFillOpacity = 0.055;

  // Views.swift:994
  static const double headerModeChipStrokeOpacity = 0.14;

  // Views.swift:988
  static const double headerModeChevronSize = 9;

  // Views.swift:987 — "· Prism Core"
  static const int headerModeSuffixColor = 0xFFC3C4C1;

  // Views.swift:1010
  static const double headerStatusChipTextSize = 9;

  // Views.swift:1013
  static const double headerStatusChipHorizontalPadding = 9;

  // Views.swift:1014
  static const double headerStatusChipHeight = 27;

  // Views.swift:1015
  static const double headerStatusChipFillOpacity = 0.035;

  // Views.swift:1016
  static const double headerStatusChipStrokeOpacity = 0.085;

  // Views.swift:1025
  static const double headerStatusDotSize = 6;

  // Views.swift:1046 — search and compact buttons are 28 × 30
  static const double headerIconButtonWidth = 28;

  // Views.swift:1048
  static const double headerIconButtonHeight = 30;

  // Views.swift:1046
  static const double headerSearchIconSize = 13;

  // Views.swift:1073
  static const double headerSettingsIconSize = 14;

  // Views.swift:1084
  static const double headerBorderWidth = 1;

  // ── Transcript ─────────────────────────────────────────────────────────
  //
  // Every chat view fills the workspace (`Views.swift:1200` sets
  // `maxWidth: .infinity` and `Views.swift:1201` left-aligns that frame).
  // 0.1.10.60 removed the old centred 820 pt cap: the `chat` view keeps only
  // its 30 pt insets, and there is no readable-width ceiling to keep.
  //
  // Views.swift:27
  static const double transcriptHorizontalPadding = 24;

  // Views.swift:1206
  static const double transcriptVerticalPadding = 28;

  // Views.swift:1176
  static const double transcriptRowSpacing = 16;

  // Views.swift:1169 — width × 0.058, clamped 40…88
  static const double emptyTitleWidthFactor = 0.058;

  // Views.swift:1169
  static const double emptyTitleMinSize = 40;

  // Views.swift:1169
  static const double emptyTitleMaxSize = 88;

  // Views.swift:1170 — width × 0.0093, clamped 6…14
  static const double emptyTitleTrackingFactor = 0.0093;

  // Views.swift:1170
  static const double emptyTitleMinTracking = 6;

  // Views.swift:1170
  static const double emptyTitleMaxTracking = 14;

  // Views.swift:1173
  static const double emptyTitlePadding = 24;

  // ── Message row ────────────────────────────────────────────────────────
  // Views.swift:1740 / 1805 — the centered `.chat` layout keeps a 28 pt
  // spacer; the `.expanded` layout this client uses has none.
  static const double messageBlockSpacing = 6;

  // Views.swift:1742
  static const double messageLabelSpacing = 8;

  // Views.swift:1744
  static const double messageLabelSize = 10;

  // Views.swift:1785 — the expanded layout keeps 12 pt around the user's
  // block and drops all padding from an answer.
  static const double messageBlockPadding = 12;

  // Views.swift:1791
  static const double messageBlockRadius = 8;

  // Views.swift:1892
  static const double messageFooterHeight = 22;

  // Views.swift:1893
  static const double messageFooterTopPadding = 1;

  // Views.swift:1818
  static const double messageFooterSpacing = 10;

  // Compact transcript density. The reference promises only that its compact
  // window mode "tightens spacing" (Views.swift:4544–4554) and does not print
  // the values, so these are this client's own: 8/4/10 pt instead of the
  // inventory's 12/6/16 pt. Colours and type sizes are unchanged.
  static const double messageCompactBlockPadding = 8;
  static const double messageCompactBlockSpacing = 4;
  static const double messageCompactRowSpacing = 10;

  // Views.swift:1821
  static const double messageTimeSize = 9;

  // Views.swift:1845
  static const double messageActionSize = 9;

  // PrismReasoningSection.swift:602
  static const double processCardRadius = 7;

  // PrismReasoningSection.swift:603
  static const double processCardPadding = 10;

  // PrismReasoningSection.swift:604
  static const double processCardFillOpacity = 0.035;

  // PrismReasoningSection.swift:605
  static const double processCardBorderOpacity = 0.13;

  // PrismReasoningSection.swift:659 — outer VStack spacing between the header
  // and the expanded body.
  static const double processSectionSpacing = 8;

  // PrismReasoningSection.swift:663 — HStack(alignment: .firstTextBaseline,
  // spacing: 6).
  static const double processHeaderSpacing = 6;

  // PrismReasoningSection.swift:665 — chevron 9 pt semibold.
  static const double processChevronSize = 9;

  // PrismReasoningSection.swift:667 — the chevron occupies a 10 pt frame.
  static const double processChevronFrameWidth = 10;

  // PrismReasoningSection.swift:669 — section title 10 pt semibold.
  static const double processTitleSize = 10;

  // PrismReasoningSection.swift:781 — reasoning body is `max(10, fontSize-1)`.
  // The transcript ships fontSize 13, so the default body is 12.
  static const double processReasoningMinTextSize = 10;

  // PrismReasoningSection.swift:760 — expanded event content is indented 14 pt.
  static const double processReasoningIndent = 14;

  // Port-owned: the SwiftUI section never truncates reasoning and lets the
  // transcript scroll. These two bounds keep one unusually long fragment from
  // making the bubble unusable without hiding any text: the body scrolls
  // inside the block and the "expand" affordance is the header itself.
  static const double reasoningBodyMaxHeight = 420;
  static const double reasoningScrollbarWidth = 3;

  // ── Process chronology (one event per reasoning fragment / tool) ──────
  // PrismReasoningSection.swift:685 — VStack spacing 6 between events.
  static const double processEventListSpacing = 6;

  // PrismReasoningSection.swift:732 — HStack(spacing: 5).
  static const double processEventHeaderSpacing = 5;

  // PrismReasoningSection.swift:734 — event chevron 8 pt semibold.
  static const double processEventChevronSize = 8;

  // PrismReasoningSection.swift:735 — the event chevron occupies 9 pt.
  static const double processEventChevronFrameWidth = 9;

  // PrismReasoningSection.swift:738 — event symbol 9 pt.
  static const double processEventIconSize = 9;

  // PrismReasoningSection.swift:741 — event title 9.5 pt medium.
  static const double processEventTitleSize = 9.5;

  // PrismReasoningSection.swift:746 — type badge 8 pt semibold.
  static const double processEventBadgeSize = 8;

  // PrismReasoningSection.swift:748 — badge horizontal padding 4 pt.
  static const double processEventBadgeHorizontalPadding = 4;

  // PrismReasoningSection.swift:749 — badge vertical padding 1 pt.
  static const double processEventBadgeVerticalPadding = 1;

  // PrismReasoningSection.swift:763 — event card padding.vertical 5.
  static const double processEventPaddingVertical = 5;

  // PrismReasoningSection.swift:764 — event card padding.horizontal 7.
  static const double processEventPaddingHorizontal = 7;

  // PrismReasoningSection.swift:901 — tool card padding 8.
  static const double processToolCardPadding = 8;

  // PrismReasoningSection.swift:903 — tool card radius 6.
  static const double processToolCardRadius = 6;

  // PrismReasoningSection.swift:903 — `Color.black.opacity(0.14)`.
  static const double processToolCardFillOpacity = 0.14;

  // PrismReasoningSection.swift:904 — accent stroke at 10%.
  static const double processToolCardBorderOpacity = 0.10;

  // PrismReasoningSection.swift:869 — code block padding 8.
  static const double processCodeBlockPadding = 8;

  // PrismReasoningSection.swift:871 — code block radius 5.
  static const double processCodeBlockRadius = 5;

  // PrismReasoningSection.swift:871 — `Color.black.opacity(0.22)`.
  static const double processCodeBlockFillOpacity = 0.22;

  // PrismReasoningSection.swift:827 / 897 — output surface at 16%.
  static const double processResultFillOpacity = 0.16;

  // PrismReasoningSection.swift:885 — "Результат" label 9 pt semibold.
  static const double processResultLabelSize = 9;

  // PrismReasoningSection.swift:896 — result viewport max height 130.
  static const double processResultMaxHeight = 130;

  // Port-owned: a tool error is a separate card state, not a red message.
  // These keep the failure readable without tinting the whole bubble.
  static const double processToolErrorFillOpacity = 0.08;
  static const double processToolErrorBorderOpacity = 0.24;
  static const double processToolErrorMaxHeight = 130;

  // Port-owned: status and duration labels sit next to the reference's type
  // badge and use the same 8 pt scale.
  static const double processStatusBadgeSize = 8;
  static const double processDurationSize = 8.5;

  // ── Composer ───────────────────────────────────────────────────────────
  // Views.swift:2725
  static const double composerHorizontalPadding = 22;

  // Views.swift:2725 — compact window
  static const double composerCompactHorizontalPadding = 14;

  // Views.swift:2726
  static const double composerTopPadding = 6;

  // Views.swift:2727
  static const double composerBottomPadding = 5;

  // Views.swift:2732
  static const double composerRadius = 8;

  // Views.swift:2647
  static const double composerFieldHorizontalPadding = 12;

  // Views.swift:2648
  static const double composerFieldVerticalPadding = 3;

  // Views.swift:2624
  static const double composerFieldMinHeight = 30;

  // Views.swift:2622
  static const double composerTextSize = 13;

  // Views.swift:2626 — maximumHeight = lines × 18 + 6
  static const double composerLineHeight = 18;

  // Views.swift:2626
  static const double composerMaxHeightExtra = 6;

  // Views.swift:2722
  static const double composerToolbarHeight = 30;

  // Views.swift:2721
  static const double composerToolbarHorizontalPadding = 7;

  // Views.swift:2665
  static const double composerToolbarSpacing = 7;

  // Views.swift:2577
  static const double composerSendSize = 22;

  // Views.swift:2577
  static const double composerSendIconSize = 12;

  // Views.swift:2781–2819 — attachment chips sit above the text field.
  static const double composerAttachmentRowHeight = 27;
  static const double composerAttachmentRowPadding = 7;
  static const double composerAttachmentChipGap = 6;
  static const double composerAttachmentChipSpacing = 5;
  static const double composerAttachmentChipHorizontalPadding = 8;
  static const double composerAttachmentChipVerticalPadding = 4;
  static const double composerAttachmentIconSize = 10;
  static const double composerAttachmentTextSize = 9;
  static const double composerAttachmentSizeTextSize = 9;
  static const double composerAttachmentRemoveSize = 11;
  static const double composerAttachmentErrorSize = 9.5;
  static const double composerAttachmentErrorTopPadding = 4;

  // Views.swift:2730
  static const double composerBorderWidth = 1;

  // ── Model picker ───────────────────────────────────────────────────────
  // Views.swift:2168
  static const double modelChipSpacing = 6;

  // Views.swift:2169 — the system "cpu" image has no prismFont, so it keeps
  // the 13 pt default body size; the chevron below is explicitly 8.
  static const double modelChipIconSize = 13;

  // Views.swift:2175
  static const double modelChipChevronSize = 8;

  // Views.swift:2179
  static const double modelChipTextSize = 10;

  // Views.swift:2181
  static const double modelChipHorizontalPadding = 9;

  // Views.swift:2182
  static const double modelChipHeight = 30;

  // Views.swift:2183 — radius and `Color.white.opacity(0.055)` fill
  static const double modelChipRadius = 6;
  static const double modelChipFillOpacity = 0.055;

  // Views.swift:2184
  static const double modelChipStrokeOpacity = 0.14;

  // Views.swift:2191 — `.prismFrame(width: 340, height: 420)`
  static const double modelPopoverWidth = 340;
  static const double modelPopoverHeight = 420;

  // Views.swift:2193
  static const double modelPopoverRadius = 10;

  // Views.swift:2274
  static const double modelPopoverPadding = 12;

  // Views.swift:2201
  static const double modelPopoverSpacing = 8;

  // Views.swift:2122
  static const double modelSearchSpacing = 8;

  // Views.swift:2124
  static const double modelSearchIconSize = 11;

  // Views.swift:2131
  static const double modelSearchTextSize = 10;

  // Views.swift:2146
  static const double modelSearchHorizontalPadding = 9;

  // Views.swift:2147
  static const double modelSearchVerticalPadding = 8;

  /// SwiftUI sizes this row from its content: a 10 pt line, 8 pt padding on
  /// each side and a 1 pt stroke on each side (Views.swift:2116–2151).
  static const double modelSearchHeight =
      modelSearchTextSize * 1.2 + modelSearchVerticalPadding * 2 + 2;

  // Views.swift:2148
  static const double modelSearchRadius = 6;

  // Views.swift:2240 — refresh/edit footer rows
  static const double modelPopoverFooterSpacing = 8;

  // Views.swift:2249
  static const double modelPopoverFooterTextSize = 10;

  // Views.swift:2280
  static const double modelProviderListSpacing = 3;

  // Views.swift:2285
  static const double modelProviderSpacing = 8;

  // Views.swift:2289
  static const double modelProviderChevronSize = 9;

  // Views.swift:2291
  static const double modelProviderTextSize = 10;

  // Views.swift:2293
  static const double modelProviderHorizontalPadding = 9;

  // Views.swift:2294
  static const double modelProviderVerticalPadding = 8;

  // Views.swift:2296
  static const double modelProviderRadius = 6;

  // Views.swift:2227 — the model list inside a provider
  static const double modelListSpacing = 5;

  // Views.swift:2357
  static const double modelRowSpacing = 8;

  // Views.swift:2361 — font of the level badge
  static const double modelRowBadgeTextSize = 9;

  // Views.swift:2363
  static const double modelRowBadgeHorizontalPadding = 5;

  // Views.swift:2364
  static const double modelRowBadgeVerticalPadding = 1;

  // Views.swift:2367
  static const double modelRowBadgeRadius = 4;

  // Views.swift:2366
  static const double modelRowBadgeFillOpacity = 0.05;

  // Views.swift:2378
  static const double modelRowTextSize = 10;

  // Views.swift:2380
  static const double modelRowHorizontalPadding = 10;

  // Views.swift:2381
  static const double modelRowVerticalPadding = 6;

  // Views.swift:2374–2376 — the selected row's system "checkmark" has no
  // prismFont either, so it inherits the 13 pt default.
  static const double modelRowCheckSize = 13;

  // Views.swift:2269 — the model management panel
  static const double modelEditorWidth = 360;
  static const double modelEditorHeight = 480;

  // Views.swift:2473
  static const double modelEditorPadding = 14;

  // Views.swift:2417
  static const double modelEditorSpacing = 10;

  // Views.swift:2419
  static const double modelEditorTitleSize = 13;

  // Views.swift:2426
  static const double modelEditorBodySize = 9;

  // Views.swift:2441
  static const double modelEditorEmptyTextSize = 10;

  // Views.swift:2484 — provider header inside the editor
  static const double modelEditorProviderSpacing = 4;

  // Views.swift:2497
  static const double modelEditorProviderHorizontalPadding = 8;

  // Views.swift:2498
  static const double modelEditorProviderVerticalPadding = 6;

  // ── Reasoning popover ──────────────────────────────────────────────────
  // Views.swift:2960
  static const double reasoningChipSpacing = 5;

  // Views.swift:2964
  static const double reasoningChipChevronSize = 8;

  // Views.swift:2967
  static const double reasoningChipTextSize = 10;

  // Views.swift:2969
  static const double reasoningChipHorizontalPadding = 8;

  // Views.swift:2970
  static const double reasoningChipHeight = 30;

  // Views.swift:2971
  static const double reasoningChipFillOpacity = 0.055;

  // Views.swift:2972
  static const double reasoningChipStrokeOpacity = 0.14;

  // Views.swift:2983
  static const double reasoningPopoverWidth = 248;

  // Views.swift:3039
  static const double reasoningPanelSpacing = 8;

  // Views.swift:3073
  static const double reasoningPanelPadding = 12;

  // Views.swift:3040
  static const double reasoningHeadingSpacing = 3;

  // Views.swift:3042
  static const double reasoningHeadingTextSize = 9;

  // Views.swift:3043
  static const double reasoningHeadingTracking = 1.1;

  // Views.swift:3049
  static const double reasoningHintTextSize = 9;

  // Views.swift:3077
  static const double reasoningToggleSpacing = 8;

  // Views.swift:3094
  static const double reasoningToggleHorizontalPadding = 8;

  // Views.swift:3095
  static const double reasoningToggleVerticalPadding = 5;

  // Views.swift:3096
  static const double reasoningToggleRadius = 6;

  // Views.swift:3096
  static const double reasoningToggleFillOpacity = 0.055;

  // Views.swift:3080
  static const double reasoningToggleTextSize = 10;

  // Views.swift:3105
  static const double reasoningLevelSpacing = 8;

  // Views.swift:3107
  static const double reasoningLevelTextSize = 11;

  // Views.swift:3118
  static const double reasoningLevelHorizontalPadding = 8;

  // Views.swift:3119
  static const double reasoningLevelVerticalPadding = 5;

  // Views.swift:3122
  static const double reasoningLevelRadius = 5;

  // Views.swift:3122
  static const double reasoningLevelSelectedFillOpacity = 0.06;

  // Views.swift:3114
  static const double reasoningLevelCheckSize = 10;

  // Views.swift:3129
  static const double reasoningInactiveOpacity = 0.45;

  // ── Command center ─────────────────────────────────────────────────────
  // Views.swift:3522 — the panel floats 24 pt inside the window
  static const double commandCenterInset = 24;

  // Views.swift:3519
  static const double commandCenterRadius = 13;

  // Views.swift:3520
  static const double commandCenterStrokeOpacity = 0.11;

  // Views.swift:3521
  static const double commandCenterShadowOpacity = 0.72;
  static const double commandCenterShadowRadius = 34;
  static const double commandCenterShadowOffsetY = 16;

  // Views.swift:3437
  static const double commandCenterBarrierOpacity = 0.68;

  // Views.swift:3439
  static const double commandCenterHeaderSpacing = 12;

  // Views.swift:3440
  static const double commandCenterBrandSpacing = 8;

  // Views.swift:3441
  static const double commandCenterGlyphSize = 17;

  // Views.swift:3442
  static const double commandCenterTitleSize = 11;

  // Views.swift:3445
  static const double commandCenterSearchSpacing = 8;

  // Views.swift:3446
  static const double commandCenterSearchIconSize = 12;

  // Views.swift:3448
  static const double commandCenterSearchTextSize = 10;

  // Views.swift:3449
  static const double commandCenterSearchShortcutSize = 9;

  // Views.swift:3451
  static const double commandCenterSearchWidth = 300;
  static const double commandCenterSearchHeight = 32;
  static const double commandCenterSearchHorizontalPadding = 10;

  // Views.swift:3453
  static const double commandCenterSearchStrokeOpacity = 0.12;

  // Views.swift:3457
  static const double commandCenterHeaderHorizontalPadding = 14;

  // Views.swift:3458
  static const double commandCenterHeaderHeight = 48;

  // Views.swift:3463
  static const double commandCenterNavSpacing = 3;

  // Views.swift:3466
  static const double commandCenterNavItemSpacing = 9;

  // Views.swift:3467
  static const double commandCenterNavIconSize = 11;
  static const double commandCenterNavIconWidth = 14;

  // Views.swift:3468
  static const double commandCenterNavTextSize = 10.5;

  // Views.swift:3472
  static const double commandCenterNavHorizontalPadding = 9;

  // Views.swift:3473
  static const double commandCenterNavItemHeight = 34;

  // Views.swift:3474
  static const double commandCenterNavItemRadius = 6;
  static const double commandCenterNavSelectedFillOpacity = 0.11;

  // Views.swift:3481 — outer padding
  static const double commandCenterNavOuterHorizontalPadding = 10;

  // Views.swift:3483
  static const double commandCenterNavWidth = 235;

  // Views.swift:3482
  static const double commandCenterNavTopPadding = 14;

  // Views.swift:3487
  static const double commandCenterContentSpacing = 18;

  // Views.swift:3488
  static const double commandCenterBreadcrumbSpacing = 7;

  // Views.swift:3494
  static const double commandCenterBreadcrumbTextSize = 9;

  // Views.swift:3498
  static const double commandCenterContentHorizontalPadding = 40;

  // Views.swift:3499
  static const double commandCenterContentTopPadding = 25;

  // Views.swift:3500
  static const double commandCenterContentBottomPadding = 32;

  // Views.swift:3512
  static const double commandCenterFooterTextSize = 8;

  // Views.swift:3513
  static const double commandCenterFooterHorizontalPadding = 13;

  // Views.swift:3514
  static const double commandCenterFooterHeight = 28;

  // Views.swift:3536 — close button glyph
  static const double commandCenterCloseIconSize = 11;

  // Views.swift:3538
  static const double commandCenterCloseSize = 29;

  // Views.swift:5752
  static const double commandCenterSectionSpacing = 15;

  // Views.swift:5753
  static const double commandCenterHeadingSize = 21;
  static const double commandCenterHeadingTracking = -0.3;

  // Views.swift:5754
  static const double commandCenterDescriptionSize = 10.5;

  // Views.swift:6123 — connection dot in the System section
  static const double connectionDotSize = 7;

  // Views.swift:3596 — ControlCard header
  static const double controlCardHeaderTextSize = 11;
  static const double controlCardHeaderHorizontalPadding = 13;
  static const double controlCardHeaderTopPadding = 13;
  static const double controlCardHeaderBottomPadding = 7;

  // Views.swift:3600
  static const double controlCardRadius = 8;

  // Views.swift:3601
  static const double controlCardStrokeOpacity = 0.07;

  // Views.swift:3617
  static const double controlRowSpacing = 18;

  // Views.swift:3618
  static const double controlRowTextSpacing = 4;

  // Views.swift:3619
  static const double controlRowTitleSize = 10.5;

  // Views.swift:3620
  static const double controlRowDescriptionSize = 9;

  // Views.swift:3625
  static const double controlRowHorizontalPadding = 13;

  // Views.swift:3626
  static const double controlRowVerticalPadding = 11;

  // Views.swift:3627
  static const double controlRowDividerOpacity = 0.055;

  /// 0.1.11.8: right-anchored dropdown in a settings row. The row pins its
  /// control to the right edge, so a select cannot be `width: infinity`
  /// anymore — it states a width that fits the longest provider/model label.
  static const double settingsSelectWidth = 240;

  // ── Markdown answer ────────────────────────────────────────────────────
  // PrismMarkdown.swift:332 — VStack spacing between blocks.
  static const double markdownBlockSpacing = 7;

  // PrismMarkdown.swift:492-499 / PrismSelectableMessageText.swift:425-433 —
  // heading point size = body size × this scale.
  static double markdownHeadingScale(int level) {
    switch (level) {
      case 1:
        return 1.55;
      case 2:
        return 1.35;
      case 3:
        return 1.2;
      case 4:
        return 1.1;
      default:
        return 1.0;
    }
  }

  // PrismSelectableMessageText.swift:383-400 — paragraph style defaults:
  // lineSpacing 3, paragraphSpacing 6.
  static const double markdownParagraphLineSpacing = 3;

  /// SF Pro's natural line box is ≈1.2× the point size. Flutter's `height` is
  /// a multiplier, while AppKit's `lineSpacing` adds points, so the markdown
  /// styles below compute `(size × factor + lineSpacing) / size`.
  static const double markdownFontLineHeightFactor = 1.2;

  // PrismMarkdown.swift:355-362 — list row: 8 pt bullet gap, 7 pt leading.
  static const double markdownListSpacing = 8;
  static const double markdownListLeading = 7;

  // PrismSelectableMessageText.swift:226-232 — list lineSpacing 2,
  // paragraphSpacing 3.
  static const double markdownListLineSpacing = 2;

  // PrismMarkdown.swift:373-379 — 2 pt bar, 1 pt radius, 24% white, 9 pt gap.
  static const double markdownQuoteBarWidth = 2;
  static const double markdownQuoteBarRadius = 1;
  static const double markdownQuoteBarOpacity = 0.24;
  static const double markdownQuoteSpacing = 9;

  // PrismMarkdown.swift:385-391 — 10 pt padding, 7 pt radius, 4.5% fill,
  // 8% stroke.
  static const double markdownCodePadding = 10;
  static const double markdownCodeRadius = 7;
  static const double markdownCodeFillOpacity = 0.045;
  static const double markdownCodeBorderOpacity = 0.08;
  static const double markdownCodeLineSpacing = 1;

  // PrismSelectableMessageText.swift:172-175 / 344-347 — code uses
  // `max(10, fontSize - 1)`.
  static const double markdownCodeFontMin = 10;
  static const double markdownCodeFontOffset = 1;

  // PrismMarkdown.swift:438-461 — table surface, rules and cell insets.
  static const double markdownTableRadius = 7;
  static const double markdownTableFillOpacity = 0.025;
  static const double markdownTableBorderOpacity = 0.10;
  static const double markdownTableHeaderFillOpacity = 0.05;
  static const double markdownTableHeaderRuleOpacity = 0.12;
  static const double markdownTableRowRuleOpacity = 0.07;
  static const double markdownTableCellHorizontalPadding = 9;
  static const double markdownTableCellVerticalPadding = 6;
  static const double markdownTableHeaderMinWidth = 64;
  static const double markdownTableBodyMinWidth = 52;
  static const double markdownTableBodyFontMin = 10;
  static const double markdownTableBodyFontOffset = 0.5;

  // PrismSelectableMessageText.swift:280 — table lineSpacing 1.
  static const double markdownTableLineSpacing = 1;

  // PrismMarkdown.swift:395 — 1 pt rule at 12% white with 3 pt vertical pad.
  static const double markdownDividerHeight = 1;
  static const double markdownDividerOpacity = 0.12;
  static const double markdownDividerVerticalPadding = 3;

  /// The per-code-block toolbar is an addition over the reference (its parser
  /// drops the fence language and has no copy button); these are this client's
  /// own numbers, kept next to the code metrics so they stay together.
  static const double markdownCodeToolbarHeight = 26;
  static const double markdownCodeToolbarLabelSize = 9;
  static const double markdownCodeToolbarSpacing = 6;

  /// Same 1.5 s window as the message-copy confirmation (Views.swift:1949-1951).
  static const int markdownCodeCopyConfirmationMs = 1500;

  // ── Approvals ──────────────────────────────────────────────────────────
  // Views.swift:2038–2113 — the confirmation card.
  static const double approvalCardPadding = 13; // Views.swift:2110
  static const double approvalCardRadius = 9; // Views.swift:2111
  static const double approvalCardFillOpacity = 0.08; // Views.swift:2111
  static const double approvalCardBorderOpacity = 0.18; // Views.swift:2112
  static const double approvalCardSpacing = 10; // Views.swift:2042
  static const double approvalCardHeaderSpacing = 6; // Views.swift:2044
  static const double approvalCardRequestSpacing = 7; // Views.swift:2060
  static const double approvalCardTopPadding = 4; // Views.swift:2102
  static const double approvalTitleSize = 12; // Views.swift:2046
  static const double approvalBodySize = 10; // Views.swift:2063
  static const double approvalCommandMaxHeight = 180; // Views.swift:2078
  static const double approvalCommandPadding = 6; // Views.swift:2079
  static const double approvalCommandRadius = 6; // Views.swift:2082
  static const double approvalToolSize = 9; // Views.swift:2086
  static const double approvalButtonSpacing = 8; // Views.swift:2092
  static const double approvalNoteSize = 9; // Views.swift:2104

  // Port-owned: SwiftUI sizes these buttons from `.borderedProminent`'s
  // control metrics, which have no Flutter equivalent. 26 pt keeps the card
  // compact next to the 10 pt body while staying a full click target.
  static const double approvalButtonHeight = 26;
  static const double approvalButtonHorizontalPadding = 10;
  static const double approvalButtonRadius = 6;
  static const double approvalButtonTextSize = 10;

  // Port-owned: the state pill has no SwiftUI counterpart (the reference
  // replaces the whole card with a notice after a timeout). Kept on the same
  // 8–9 pt scale as the card's metadata.
  static const double approvalStatusSize = 8.5;
  static const double approvalStatusPaddingHorizontal = 6;
  static const double approvalStatusPaddingVertical = 2;
  static const double approvalStatusRadius = 4;
  static const double approvalStatusDotSize = 5;

  // PrismAutoApproveBanner.swift:144–203 — the persistent chat strip.
  static const double autoApproveBannerSpacing = 10; // :156
  static const double autoApproveBannerIconSize = 13; // :158
  static const double autoApproveBannerTitleSize = 11; // :163
  static const double autoApproveBannerDetailSize = 9; // :169
  static const double autoApproveBannerPaddingHorizontal = 12; // :190
  static const double autoApproveBannerPaddingVertical = 8; // :191
  static const double autoApproveBannerRadius = 8; // :194
  static const double autoApproveBannerFillOpacity = 0.10; // :193
  static const double autoApproveBannerBorderOpacity = 0.32; // :198
  // Port-owned: `.controlSize(.small)` has no Flutter metric; 24 pt matches
  // the compact chrome buttons used by the header.
  static const double autoApproveBannerButtonHeight = 24;
  // Views.swift:1160–1161 — the strip sits above the transcript.
  static const double autoApproveBannerOuterHorizontalPadding = 30;
  static const double autoApproveBannerOuterTopPadding = 10;

  // ── Modes and mode actions (0.1.10.14) ───────────────────────────────────
  //
  // The reference opens a 900 × 790 full-screen overlay (`Views.swift:3134`,
  // `.prismFrame(maxWidth: 900, maxHeight: 790)`) with 3 columns of 94 pt
  // tiles. A Flutter popover anchored under the 30 pt chip keeps the same
  // row anatomy — initial box, label, description, checkmark — at popover
  // scale; these are the port's own numbers, not the overlay's.
  static const double modePickerWidth = 352;
  static const double modePickerMaxHeight = 430;
  static const double modePanelPadding = 14;
  static const double modePanelSpacing = 10;
  static const double modeRowSpacing = 6;
  static const double modeRowRadius = 8;
  static const double modeRowPadding = 11;
  static const double modeRowBadgeSize = 26;
  static const double modeRowBadgeRadius = 7;
  static const double modeRowTitleSize = 11.5;
  static const double modeRowHintSize = 10;
  static const double modeRowMinHeight = 54;
  static const double modePanelHeadingSize = 9;
  static const double modePanelHeadingTracking = 1.2;

  // Mode action panel: one row per core action, title over its hint
  // (`PrismCompactAttachmentMenu.swift:193–199` shows title only in the menu;
  // the hint travels as `.help`, so the Flutter port draws it as a second line
  // instead of a tooltip it cannot show inside a popover).
  static const double modeActionsPopoverWidth = 380;
  static const double modeActionsPanelMaxHeight = 360;
  static const double actionRowMinHeight = 46;
  static const double actionRowSpacing = 4;
  static const double actionRowPadding = 9;
  static const double actionRowTitleSize = 11;
  static const double actionRowHintSize = 9.5;
  // `PrismCompactAttachmentMenuContract.buttonSize` is 22 × 22.
  static const double modeActionsTriggerSize = 22;
  // `PrismComposerActionChip` (Views.swift:2912–2938): 8 pt side padding,
  // 3 pt vertical, 10 pt text, capsule.
  static const double composerActionChipHorizontalPadding = 8;
  static const double composerActionChipVerticalPadding = 3;
  static const double composerActionChipTextSize = 10;
  static const double composerActionChipRadius = 999;

  // ── Loading states (0.1.10.18) ──────────────────────────────────────────
  //
  // The reference shows a `ProgressView` (Views.swift:659, 1178, 4488, 4915)
  // while a list or transcript is read. A spinner alone leaves a 268 pt column
  // blank, so the port keeps the spinner where SwiftUI has one and adds a
  // static row skeleton for the first paint. These numbers are the port's own
  // and deliberately reuse the sidebar row anatomy above.
  static const double skeletonFillOpacity = 0.055; // matches Views.swift:3627
  static const double skeletonRadius = 3;
  static const double skeletonLineHeight = 6;
  static const double skeletonTitleHeight = 7;
  static const double skeletonRowHeight = 34;
  static const double skeletonRowHorizontalPadding = 9;
  static const double skeletonRowVerticalPadding = 8;
  static const double skeletonRowSpacing = 3;
  static const double skeletonDotSize = 7;
  static const double skeletonTextSpacing = 6;
  static const double skeletonCardPadding = 13;
  static const double skeletonCardSpacing = 7;

  // ── Thinking indicator (0.1.10.18) ──────────────────────────────────────
  // Views.swift:2017–2033 — `PrismThinkingIndicator`: 9 pt gap, 12 × 9 pt
  // insets, 8 pt radius, accent 4.5 % fill and 12 % stroke, 10 pt medium text.
  static const double thinkingIndicatorSpacing = 9;
  static const double thinkingIndicatorHorizontalPadding = 12;
  static const double thinkingIndicatorVerticalPadding = 9;
  static const double thinkingIndicatorRadius = 8;
  static const double thinkingIndicatorFillOpacity = 0.045;
  static const double thinkingIndicatorBorderOpacity = 0.12;
  static const double thinkingIndicatorTextSize = 10;
  static const double thinkingIndicatorSpinnerSize = 11;

  // ── Motion (0.1.10.18) ──────────────────────────────────────────────────
  //
  // Views.swift uses `.easeInOut(duration: 0.16)` for the sidebar (line 290)
  // and `.easeOut(duration: 0.14)` for the search strip (line 1038); hover
  // fills are instant in SwiftUI and read as 90–120 ms here.
  static const Duration fastTransition = Duration(milliseconds: 90);
  static const Duration stateTransition = Duration(milliseconds: 140);
  static const Duration skeletonFade = Duration(milliseconds: 220);

  // ── Port-owned interaction accents ──────────────────────────────────────
  //
  // SwiftUI rows have no hover fill; these quiet overlays stay inside the
  // palette that already exists in Views.swift (white 3.5–5.5 % chrome) and
  // are only used where the macOS pointer would land.
  static const double rowHoverFillOpacity = 0.045;
  static const double focusRingOpacity = 0.55;

  // ── Derived layout ─────────────────────────────────────────────────────

  /// Empty-chat wordmark size: `min(88, max(40, width * 0.058))`
  /// (Views.swift:1169).
  static double emptyTitleSize(double width) => (width * emptyTitleWidthFactor)
      .clamp(emptyTitleMinSize, emptyTitleMaxSize);

  /// Empty-chat tracking: `min(14, max(6, width * 0.0093))`
  /// (Views.swift:1170).
  static double emptyTitleTracking(double width) =>
      (width * emptyTitleTrackingFactor).clamp(
        emptyTitleMinTracking,
        emptyTitleMaxTracking,
      );
}
