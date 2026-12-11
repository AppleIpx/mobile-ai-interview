import 'package:aiinterview_mobile/main.dart' as app;
import 'package:flet_integration_test/flet_integration_test.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

void main() => runFletDeviceTest(
  appMain: (args) {
    // The device test enters text with WidgetTester. Keep the system keyboard
    // from covering the controls driven by that same synthetic input.
    final input = IntegrationTestWidgetsFlutterBinding.instance.testTextInput;
    input.register();
    addTearDown(input.unregister);
    app.main(args);
  },
);
