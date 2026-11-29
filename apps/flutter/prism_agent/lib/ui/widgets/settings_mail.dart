part of 'settings_window.dart';

/// The editable mail account: IMAP, SMTP, password and the three actions of
/// `PrismMailSettings.swift:234–377`.
///
/// The password draft is write-only. It starts empty on every rebuild, is sent
/// only when non-empty (`PrismMailConfig.toSetParams` omits it otherwise) and
/// is never mirrored into `PrismMailConfig` or into a status line.
class _MailForm extends StatefulWidget {
  const _MailForm({
    super.key,
    required this.initial,
    required this.saving,
    required this.testing,
    required this.loading,
    required this.testMessage,
    required this.testOk,
    required this.testFolders,
    required this.status,
    required this.onSave,
    required this.onTest,
    required this.onRefresh,
  });

  final PrismMailConfig initial;
  final bool saving;
  final bool testing;
  final bool loading;
  final String? testMessage;
  final bool testOk;
  final String testFolders;
  final String? status;
  final Future<String?> Function(PrismMailConfig config, String password)
  onSave;
  final Future<void> Function(PrismMailConfig config, String password) onTest;
  final Future<void> Function() onRefresh;

  @override
  State<_MailForm> createState() => _MailFormState();
}

class _MailFormState extends State<_MailForm> {
  late final TextEditingController _host = TextEditingController(
    text: widget.initial.host,
  );
  late final TextEditingController _port = TextEditingController(
    text: '${widget.initial.port}',
  );
  late final TextEditingController _username = TextEditingController(
    text: widget.initial.username,
  );
  late final TextEditingController _mailbox = TextEditingController(
    text: widget.initial.mailbox,
  );
  late final TextEditingController _smtpHost = TextEditingController(
    text: widget.initial.smtpHost,
  );
  late final TextEditingController _smtpPort = TextEditingController(
    text: '${widget.initial.smtpPort}',
  );
  late final TextEditingController _from = TextEditingController(
    text: widget.initial.from,
  );
  final TextEditingController _password = TextEditingController();

  String? _validation;
  String? _error;
  List<String> _pendingClear = const <String>[];
  bool _clearConfirmed = false;
  bool _hideTestResult = false;

  @override
  void dispose() {
    _host.dispose();
    _port.dispose();
    _username.dispose();
    _mailbox.dispose();
    _smtpHost.dispose();
    _smtpPort.dispose();
    _from.dispose();
    _password.dispose();
    super.dispose();
  }

  bool get _busy => widget.saving || widget.testing || widget.loading;

  @override
  Widget build(BuildContext context) {
    final passwordHint = widget.initial.passwordSaved
        ? tr('settings.mail.password_saved_hint')
        : tr('settings.mail.password_not_saved_hint');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: <Widget>[
        _SettingsCard(
          title: tr('settings.mail.imap_card'),
          children: <Widget>[
            _SettingsRow(
              title: tr('settings.mail.imap_host'),
              description: tr('settings.mail.imap_host_desc'),
              control: _field(
                key: const Key('settings_mail_host_input'),
                controller: _host,
                hint: 'imap.example.com',
              ),
            ),
            _SettingsRow(
              title: tr('settings.mail.imap_port'),
              description: tr('settings.mail.imap_port_desc'),
              control: _narrowField(
                key: const Key('settings_mail_port_input'),
                controller: _port,
                hint: '993',
              ),
            ),
            _SettingsRow(
              title: tr('settings.mail.login'),
              description: tr('settings.mail.login_desc'),
              control: _field(
                key: const Key('settings_mail_username_input'),
                controller: _username,
                hint: 'user@example.com',
              ),
            ),
            _SettingsRow(
              title: tr('settings.mail.default_folder'),
              description: tr('settings.mail.folder_desc'),
              control: _narrowField(
                key: const Key('settings_mail_mailbox_input'),
                controller: _mailbox,
                hint: 'INBOX',
                width: 160,
                numeric: false,
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.mail.smtp_card'),
          children: <Widget>[
            _SettingsRow(
              title: tr('settings.mail.smtp_host'),
              description: tr('settings.mail.smtp_host_empty'),
              control: _field(
                key: const Key('settings_mail_smtp_input'),
                controller: _smtpHost,
                hint: 'smtp.example.com',
              ),
            ),
            _SettingsRow(
              title: tr('settings.mail.smtp_port'),
              description: tr('settings.mail.smtp_port_desc'),
              control: _narrowField(
                key: const Key('settings_mail_smtp_port_input'),
                controller: _smtpPort,
                hint: '465',
              ),
            ),
            _SettingsRow(
              title: tr('settings.mail.from_address'),
              description: tr('settings.mail.from_empty'),
              control: _field(
                key: const Key('settings_mail_from_input'),
                controller: _from,
                hint: 'user@example.com',
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.mail.password_card'),
          children: <Widget>[
            _SettingsRow(
              title: tr('settings.mail.app_password'),
              description: passwordHint,
              control: _field(
                key: const Key('settings_mail_password_input'),
                controller: _password,
                hint: tr('settings.mail.new_password'),
                obscure: true,
              ),
            ),
            _SettingsNote(
              tr('settings.mail.keychain_note'),
              key: const Key('settings_mail_keychain_note'),
            ),
          ],
        ),
        Padding(
          padding: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.controlRowHorizontalPadding,
            vertical: 2,
          ),
          child: Row(
            spacing: 8,
            children: <Widget>[
              _SettingsButton(
                key: const Key('settings_mail_save'),
                label: widget.saving
                    ? tr('settings.mail.saving')
                    : tr('common.save'),
                prominent: true,
                onPressed: _busy ? null : _save,
              ),
              _SettingsButton(
                key: const Key('settings_mail_test'),
                label: widget.testing
                    ? tr('settings.mail.testing')
                    : tr('settings.mail.check'),
                onPressed: _busy ? null : _test,
              ),
              _SettingsButton(
                key: const Key('settings_mail_refresh'),
                label: widget.loading
                    ? tr('settings.mail.refreshing')
                    : tr('settings.mail.refresh'),
                onPressed: _busy ? null : _refresh,
              ),
              if (widget.status != null)
                Text(
                  widget.status!,
                  key: const Key('settings_mail_saved'),
                  style: prismTextStyle(size: 9, color: PrismColors.muted),
                ),
            ],
          ),
        ),
        if (_pendingClear.isNotEmpty)
          _SettingsCard(
            title: tr('settings.mail.clear_card'),
            children: <Widget>[
              _SettingsNote(
                tr(
                  'settings.mail.clear_confirm',
                  args: {'fields': _pendingClear.join(', ')},
                ),
                key: const Key('settings_mail_clear_confirm'),
                danger: true,
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  PrismMetrics.controlRowHorizontalPadding,
                  0,
                  PrismMetrics.controlRowHorizontalPadding,
                  PrismMetrics.controlRowVerticalPadding,
                ),
                child: Row(
                  spacing: 6,
                  children: <Widget>[
                    _SettingsButton(
                      key: const Key('settings_mail_clear_yes'),
                      label: tr('settings.mail.clear_yes'),
                      danger: true,
                      onPressed: _busy ? null : _confirmClear,
                    ),
                    _SettingsButton(
                      key: const Key('settings_mail_clear_no'),
                      label: tr('settings.mail.clear_no'),
                      onPressed: _busy ? null : _cancelClear,
                    ),
                  ],
                ),
              ),
            ],
          ),
        if (_validation != null)
          Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: PrismMetrics.controlRowHorizontalPadding,
            ),
            child: Text(
              _validation!,
              key: const Key('settings_mail_validation'),
              style: prismTextStyle(
                size: 9,
                height: 1.45,
                color: PrismColors.danger,
              ),
            ),
          ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: PrismMetrics.controlRowHorizontalPadding,
            ),
            child: Text(
              tr('settings.mail.error_prefix', args: {'detail': _error}),
              key: const Key('settings_mail_save_error'),
              style: prismTextStyle(
                size: 9,
                height: 1.45,
                color: PrismColors.danger,
              ),
            ),
          ),
        if (widget.testMessage != null && !_hideTestResult) ...<Widget>[
          Text(
            widget.testMessage!,
            key: const Key('settings_mail_test_result'),
            style: prismTextStyle(
              size: 10,
              weight: FontWeight.w500,
              height: 1.45,
              color: widget.testOk ? PrismColors.text : PrismColors.danger,
            ),
          ),
          if (widget.testOk && widget.testFolders.isNotEmpty)
            Text(
              widget.testFolders,
              key: const Key('settings_mail_test_folders'),
              style: prismMonoStyle(fontSize: 9, color: PrismColors.dim),
            ),
        ],
        Text(
          tr('settings.mail.test_note'),
          key: const Key('settings_mail_test_note'),
          style: prismTextStyle(size: 9, height: 1.45, color: PrismColors.dim),
        ),
      ],
    );
  }

  Widget _field({
    required Key key,
    required TextEditingController controller,
    required String hint,
    bool obscure = false,
  }) {
    // PrismMailSettings.swift:419 — 250 pt text field in the reference form.
    // 0.1.11.8: the row now pins its control to the right edge, so the field
    // states its own 250 pt instead of being sized by the row's `Flexible`.
    return ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 250),
      child: SizedBox(
        width: 250,
        child: _SettingsTextField(
          key: key,
          controller: controller,
          hint: hint,
          obscureText: obscure,
          onChanged: (_) => _markEdited(),
        ),
      ),
    );
  }

  Widget _narrowField({
    required Key key,
    required TextEditingController controller,
    required String hint,
    double width = 86,
    bool numeric = true,
  }) {
    // PrismMailSettings.swift:429 — 86 pt port field.
    return ConstrainedBox(
      constraints: BoxConstraints(maxWidth: width),
      child: SizedBox(
        width: width,
        child: _SettingsTextField(
          key: key,
          controller: controller,
          hint: hint,
          numeric: numeric,
          onChanged: (_) => _markEdited(),
        ),
      ),
    );
  }

  void _markEdited() {
    if (_hideTestResult &&
        _pendingClear.isEmpty &&
        !_clearConfirmed &&
        _validation == null) {
      return;
    }
    setState(() {
      _hideTestResult = true;
      _pendingClear = const <String>[];
      _clearConfirmed = false;
      _validation = null;
      _error = null;
    });
  }

  String? _validate() {
    final host = _host.text.trim();
    if (host.isEmpty) {
      return tr('settings.mail.validation.host_required');
    }
    if (_badHost(host)) {
      return tr('settings.mail.validation.host_format');
    }
    if (_username.text.trim().isEmpty) {
      return tr('settings.mail.validation.username_required');
    }
    final port = int.tryParse(_port.text.trim());
    if (port == null || port < 1 || port > 65535) {
      return tr('settings.mail.validation.imap_port');
    }
    final smtpPort = int.tryParse(_smtpPort.text.trim());
    if (smtpPort == null || smtpPort < 1 || smtpPort > 65535) {
      return tr('settings.mail.validation.smtp_port');
    }
    final smtpHost = _smtpHost.text.trim();
    if (smtpHost.isNotEmpty && _badHost(smtpHost)) {
      return tr('settings.mail.validation.smtp_host_format');
    }
    return null;
  }

  static bool _badHost(String value) {
    return value.contains('://') ||
        value.contains('/') ||
        value.contains('@') ||
        value.contains(' ');
  }

  /// Saved optional values a blank field would replace with a fallback. Host
  /// and login are required, so an empty value there is blocked by validation
  /// and can never erase the stored account by accident.
  List<String> _clearedSavedFields() {
    final cleared = <String>[];
    final initial = widget.initial;
    if (initial.smtpHost.isNotEmpty &&
        initial.smtpHost != initial.host &&
        _smtpHost.text.trim().isEmpty) {
      cleared.add(tr('settings.mail.smtp_host'));
    }
    if (initial.from.isNotEmpty &&
        initial.from != initial.username &&
        _from.text.trim().isEmpty) {
      cleared.add(tr('settings.mail.from_address'));
    }
    if (initial.mailbox.isNotEmpty &&
        initial.mailbox != 'INBOX' &&
        _mailbox.text.trim().isEmpty) {
      cleared.add(tr('settings.mail.default_folder'));
    }
    return cleared;
  }

  PrismMailConfig _config() {
    final mailbox = _mailbox.text.trim();
    return PrismMailConfig(
      host: _host.text.trim(),
      port: int.parse(_port.text.trim()),
      username: _username.text.trim(),
      smtpHost: _smtpHost.text.trim(),
      smtpPort: int.parse(_smtpPort.text.trim()),
      from: _from.text.trim(),
      mailbox: mailbox.isEmpty ? 'INBOX' : mailbox,
      passwordSaved: widget.initial.passwordSaved,
      configured: widget.initial.configured,
    );
  }

  Future<void> _save() async {
    final validation = _validate();
    if (validation != null) {
      setState(() {
        _validation = validation;
        _pendingClear = const <String>[];
        _clearConfirmed = false;
      });
      return;
    }
    final cleared = _clearedSavedFields();
    if (cleared.isNotEmpty && !_clearConfirmed) {
      setState(() {
        _validation = null;
        _pendingClear = cleared;
        _clearConfirmed = false;
      });
      return;
    }
    setState(() {
      _validation = null;
      _pendingClear = const <String>[];
      _clearConfirmed = false;
      _error = null;
    });
    final error = await widget.onSave(_config(), _password.text);
    if (!mounted) {
      return;
    }
    if (error != null) {
      setState(() => _error = error);
      return;
    }
    // The parent rebuilds the form from the core's answer, so the password
    // draft disappears with it; clearing here also covers a parent that keeps
    // the same key.
    _password.clear();
    setState(() {});
  }

  Future<void> _confirmClear() async {
    setState(() => _clearConfirmed = true);
    await _save();
  }

  void _cancelClear() {
    setState(() {
      _pendingClear = const <String>[];
      _clearConfirmed = false;
    });
  }

  Future<void> _test() async {
    final validation = _validate();
    if (validation != null) {
      setState(() {
        _validation = validation;
        _pendingClear = const <String>[];
      });
      return;
    }
    setState(() {
      _validation = null;
      _pendingClear = const <String>[];
      _error = null;
      _hideTestResult = false;
    });
    await widget.onTest(_config(), _password.text);
  }

  Future<void> _refresh() async {
    setState(() {
      _validation = null;
      _error = null;
      _pendingClear = const <String>[];
      _hideTestResult = false;
    });
    await widget.onRefresh();
  }
}
