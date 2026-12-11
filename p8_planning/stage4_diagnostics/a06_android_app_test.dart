import 'package:flet_client/main.dart' as app;
import 'package:flet_integration_test/flet_integration_test.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

void main() => runFletHostTest(
  appMain: app.main,
  assignTester: (tester) {
    // WidgetTester.enterText supplies the text. Keep Android's real IME from
    // also changing the viewport while this host test drives Flutter controls.
    final input = IntegrationTestWidgetsFlutterBinding.instance.testTextInput;
    input.register();
    addTearDown(input.unregister);
    app.tester = tester;
  },
);
