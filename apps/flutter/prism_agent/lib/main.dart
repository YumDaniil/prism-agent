import 'package:material_ui/material_ui.dart';

import 'app.dart';
import 'core/mode_store.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final store = PrismModeStore.standard();
  // Read the client-side language before the first frame, so a restart opens
  // in the language the user chose instead of flashing Russian first.
  await restoreSavedLanguage(store);
  runApp(PrismAgentApp(modeStore: store));
}
