import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

void main() {
  const simulatedInput = bool.fromEnvironment('P8_SIMULATED_INPUT');
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('enterText reaches both editable fields and callbacks', (
    tester,
  ) async {
    if (simulatedInput) {
      tester.testTextInput.register();
      addTearDown(tester.testTextInput.unregister);
    }
    const email = Key('email');
    const password = Key('password');
    String? changedEmail;
    String? changedPassword;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Column(
            children: [
              TextFormField(
                key: email,
                autofocus: true,
                keyboardType: TextInputType.emailAddress,
                onChanged: (value) => changedEmail = value,
              ),
              TextFormField(
                key: password,
                obscureText: true,
                onChanged: (value) => changedPassword = value,
              ),
            ],
          ),
        ),
      ),
    );
    expect(tester.testTextInput.isRegistered, simulatedInput);
    await tester.enterText(find.byKey(email), 'probe@example.invalid');
    await tester.enterText(find.byKey(password), 'TestInputProbe42');

    final editable = tester.widget<EditableText>(
      find.descendant(
        of: find.byKey(password),
        matching: find.byType(EditableText),
      ),
    );
    // Log booleans only. Checking both boundaries helps distinguish a dropped
    // input update from an edit sent to the wrong focused field.
    final observations = {
      'simulated_input': simulatedInput,
      'email_callback': changedEmail == 'probe@example.invalid',
      'password_focused': editable.focusNode.hasFocus,
      'password_controller': editable.controller.text == 'TestInputProbe42',
      'password_callback': changedPassword == 'TestInputProbe42',
    };
    debugPrint('P8_TEXT_INPUT_PROBE $observations');
    expect(observations['email_callback'], isTrue);
    expect(observations['password_focused'], isTrue);
    expect(observations['password_controller'], isTrue);
    expect(observations['password_callback'], isTrue);
  });
}
