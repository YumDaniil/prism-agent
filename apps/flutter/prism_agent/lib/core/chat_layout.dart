/// How the transcript uses the workspace to the right of the sidebar.
///
/// The two values are kept only as the stored preference «Внешний вид → Вид
/// чата», so a person who already chose one keeps that choice in
/// `client-state.json`. They no longer change the width of anything.
///
/// 0.1.10.60: the `chat` view used to cap the feed at a centred 820 pt column.
/// At a 912 pt workspace that left the transcript and the settings panes
/// narrower than the window for no benefit, and a stored `chat` value quietly
/// shrank every surface. The feed, the settings window and the command centre
/// now always span the whole workspace; the view only decides the side insets
/// (30 pt for the calmer `chat` look, 24 pt otherwise).
enum PrismChatLayout {
  chat('chat'),
  expanded('expanded');

  const PrismChatLayout(this.storageValue);

  /// The value written to `client-state.json` and the reference's
  /// `prism.chat.layout` string.
  final String storageValue;

  /// Width cap of the message column. Always the whole workspace: a reading
  /// column is not the product contract any more.
  double get transcriptMaxWidth => double.infinity;

  /// Side insets around the message column (`Views.swift:1202`,
  /// `PrismChatLayoutMetrics`): 30 pt for the `chat` look, 24 pt otherwise.
  double get transcriptHorizontalPadding => this == chat ? 30 : 24;

  /// Never centre the column: there is no cap left to centre.
  bool get centersTranscript => false;

  /// The shipped default; a missing stored value resolves to it.
  static const PrismChatLayout initial = PrismChatLayout.expanded;

  static PrismChatLayout fromStorage(Object? value) {
    return value == expanded.storageValue ? expanded : chat;
  }
}
