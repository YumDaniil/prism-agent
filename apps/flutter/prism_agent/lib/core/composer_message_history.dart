/// Per-chat history of what the person sent, recalled with ↑/↓ in the
/// composer.
///
/// Port of `PrismComposerMessageHistory` (`PrismComposerMessageHistory.swift`),
/// one chat at a time, with the same navigation rules:
///
/// * [moveUp] with no navigation in progress remembers [currentDraft] and
///   lands on the LAST sent message; every further ↑ walks one message back
///   and stops on the first one.
/// * [moveDown] walks forward; past the newest message it returns the draft
///   remembered by [moveUp] and ends navigation.
/// * Sending a message, replacing the chat's history, or switching to another
///   chat drops any navigation, so ↑ always starts from the newest message.
class ComposerMessageHistory {
  final Map<String, _ChatHistory> _chats = <String, _ChatHistory>{};

  /// The sent messages of [chatId], oldest first.
  List<String> messagesFor(String chatId) =>
      List<String>.unmodifiable(_chats[chatId]?.messages ?? const <String>[]);

  /// Appends a message the person just sent. Only non-empty text counts; a
  /// blank press of Enter is not a message worth recalling.
  void recordSent(String chatId, String text) {
    if (text.trim().isEmpty) {
      return;
    }
    final state = _chats.putIfAbsent(chatId, _ChatHistory.new);
    state.messages.add(text);
    state.resetNavigation();
  }

  /// Replaces the chat's history with [messages] (the user rows of a stored
  /// transcript), dropping blank entries. Navigation ends here too.
  void replaceSent(String chatId, List<String> messages) {
    if (_chats[chatId] == null && messages.every((m) => m.trim().isEmpty)) {
      return;
    }
    final nonempty = messages.where((m) => m.trim().isNotEmpty).toList();
    final state = _chats.putIfAbsent(chatId, _ChatHistory.new);
    if (_sameMessages(state.messages, nonempty)) {
      return;
    }
    state.messages
      ..clear()
      ..addAll(nonempty);
    state.resetNavigation();
  }

  /// The previous sent message for [chatId]; null when the chat has none.
  String? moveUp(String chatId, String currentDraft) {
    final state = _chats[chatId];
    if (state == null || state.messages.isEmpty) {
      return null;
    }
    final int nextIndex;
    final current = state.navigationIndex;
    if (current != null) {
      nextIndex = current - 1 < 0 ? 0 : current - 1;
    } else {
      state.navigationDraft = currentDraft;
      nextIndex = state.messages.length - 1;
    }
    state.navigationIndex = nextIndex;
    return state.messages[nextIndex];
  }

  /// The next sent message, or — past the newest one — the draft remembered
  /// by [moveUp], which ends navigation. Null while not navigating.
  String? moveDown(String chatId) {
    final state = _chats[chatId];
    final current = state?.navigationIndex;
    if (state == null || current == null) {
      return null;
    }
    final next = current + 1;
    if (next < state.messages.length) {
      state.navigationIndex = next;
      return state.messages[next];
    }
    final draft = state.navigationDraft;
    state.resetNavigation();
    return draft;
  }

  /// True while ↑/↓ recall is walking this chat's history.
  bool isNavigating(String chatId) =>
      _chats[chatId]?.navigationIndex != null;

  /// Forgets chats the client no longer holds, so a long session does not
  /// keep every closed chat's text in memory.
  void retainOnly(Iterable<String> chatIds) {
    final keep = chatIds.toSet();
    _chats.removeWhere((id, _) => !keep.contains(id));
  }

  static bool _sameMessages(List<String> a, List<String> b) {
    if (a.length != b.length) {
      return false;
    }
    for (var i = 0; i < a.length; i++) {
      if (a[i] != b[i]) {
        return false;
      }
    }
    return true;
  }
}

class _ChatHistory {
  final List<String> messages = <String>[];
  int? navigationIndex;
  String? navigationDraft;

  void resetNavigation() {
    navigationIndex = null;
    navigationDraft = null;
  }
}
