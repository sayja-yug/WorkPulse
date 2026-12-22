# Arboris Group mobile

Step 2 adds sign-in with an optional company, secure session restoration, business switching and sign-out. Choose a company and continue, or tap **Sign in with email** to let Django choose the active membership. Step 3 opens Home after sign-in. Use Account to switch your membership or sign out. Home shows your personal workday, a team summary or platform totals according to your account. Pull down to refresh. Notifications supports individual and bulk read actions, with additional pages available through Load more. Its badge counts unread items on loaded pages and adds a plus sign when more pages exist.

This version uses the accompanying Django notification view to validate the selected company after JWT authentication. Deploy that change with the client before using a remote backend. Step 4 adds the Attendance tab for authorized accounts. Select My records for personal punches and history or Team for the scoped register and field staff. Review the confirmation before submitting a real punch. Use the accompanying backend code for the new roster endpoint and attendance version checks.

Step 6 adds Shifts and Leave shortcuts on Home for authorized company members. Use the matching Django backend for leave types and decision checks.

Step 7 adds Finance on Home. Choose Payroll, Payroll policy, Payslips, Advances or Cashbook based on your permissions. Disbursement records an external payment and sends notifications.

Step 8 adds Reports & administration and a separate Platform administration screen. Use the matching Django backend for read-only subscription and invoice routes, restricted platform billing and status checks.

The device stores a rotating token pair and selected business ID in secure storage scoped to the API URL. Passwords and database credentials are never saved by the app. Sign-out clears local storage even if server revocation cannot be reached. Use the debug HTTP build only with the trusted local USB tunnel. Use HTTPS for remote servers.

## Step 5 — People

Open **People** and choose a section from **Directory**. Available choices depend on your company and permissions. Tap an employee to see the profile and employment history. Use the plus button to add a record or the menu to export the filtered directory, download a template or import a spreadsheet. Imports can save valid rows while skipping errors. Check the result before retrying to avoid duplicate records.

## Step 11 Standalone Android testing

The public Render API address is in [config/render.json](config/render.json). This file contains only the HTTPS endpoint. Keep all database and signing credentials out of Dart defines. Run these commands in WorkPulse/mobile for a Samsung ARM64 test device.

```powershell
flutter pub get
flutter test --dart-define-from-file=config/render.json
flutter build apk --profile --target-platform android-arm64 --dart-define-from-file=config/render.json
$adb = "$env:LOCALAPPDATA\Android\sdk\platform-tools\adb.exe"
& $adb install -r build/app/outputs/flutter-apk/app-profile.apk
```

The profile APK is for device testing. It needs internet access and can run away from the computer. Launch Arboris Group and sign in once for the new host. Account shows the active server name. A sleeping service may take up to 90 seconds to respond. Wait for an answer before retrying a submission.

Step 12 deployed backend commit 3c67c9b to Render on 15 December 2026. The existing standalone profile build reads mobile_api_version 1 from auth/me/?include=session on startup. If the older server warning is still visible, close and reopen the app. Access depends on the signed-in account and selected company. Use the read-only subscription routes for billing screens.

## Run on Android over USB

Start the existing Django server on port 8000. Connect an Android emulator or USB debugging device, then run the following in PowerShell from WorkPulse/mobile. The port forwarding keeps Django's existing host restrictions intact. Repeat the reverse command after reconnecting the device.

```powershell
flutter pub get
flutter devices
& "$env:LOCALAPPDATA\Android\sdk\platform-tools\adb.exe" reverse tcp:8000 tcp:8000
flutter run --dart-define=API_BASE_URL=http://127.0.0.1:8000/api/v1
```

For a standalone phone use an accessible HTTPS API instead of port forwarding. Replace the example host with your server. Rebuild whenever you change the URL.

```powershell
flutter run --dart-define=API_BASE_URL=https://example.org/api/v1
```

On macOS with Xcode, select an iOS simulator and use the same HTTPS command. For a Django server on the same Mac, use the local loopback URL. Release builds require HTTPS. Never put a database URL or password into a Dart define.

## Check and build

```powershell
dart format lib test
flutter analyze
flutter test
flutter build apk --debug --dart-define=API_BASE_URL=http://127.0.0.1:8000/api/v1
```

The local debug APK uses the same Android port forwarding as above. The output path is build/app/outputs/flutter-apk/app-debug.apk. Debug and profile builds use com.arborisgroup.workpulse_mobile (Arboris Group).

See [the milestone checklist](docs/parity.md).

## Step 9 Android checks

For an ARM64 phone such as the Samsung SM-A266B, run these commands from WorkPulse/mobile. The debug build requires Django on port 8000 and an authorized USB connection. Use the universal debug command above for other architectures.

```powershell
flutter doctor -v
flutter pub get --offline
dart format lib test
flutter test --no-pub --reporter expanded
flutter analyze --no-pub
flutter build apk --debug --target-platform android-arm64 --no-pub --dart-define=API_BASE_URL=http://127.0.0.1:8000/api/v1
$adb = "$env:LOCALAPPDATA\Android\sdk\platform-tools\adb.exe"
& $adb devices
& $adb reverse tcp:8000 tcp:8000
& $adb install -r build/app/outputs/flutter-apk/app-debug.apk
& $adb shell am start -W -n com.arborisgroup.workpulse_mobile/.MainActivity
```

For a first install without a package cache, use flutter pub get online. The debug APK remains in build/app/outputs/flutter-apk/app-debug.apk.

### App branding

Run `./tool/build_brand.ps1` from the mobile directory in Windows PowerShell to regenerate the WorkPulse mark, Android launcher layers, iOS icon catalog and splash assets. The dark green background also appears in Android values/colors.xml, the iOS launch storyboard and lib/brand.dart. The workspace loading screen uses the existing session restore request without a timer.

### Preparing a production build

1. Release builds use com.arborisgroup.workpulse (WorkPulse) and have their own sign-in. Increment the version code in pubspec.yaml before distributing an update.
2. Use your existing upload keystore. Store its path and credentials in the ignored android/key.properties file on the build machine. The four property names are storeFile, storePassword, keyAlias and keyPassword. For storeFile use an absolute path with forward slashes or a path relative to the android directory. Keep the keystore outside the repository.
3. Keep encrypted backups of the keystore and signing credentials outside the checkout before moving machines or deleting the project. A fresh clone needs the same private key and a restored android/key.properties. Never commit or share either file.
4. Run the APK command for direct installation or the app bundle command for Play distribution. Both use the Render HTTPS API.

```powershell
flutter build apk --release --dart-define-from-file=config/render.json
flutter build appbundle --release --dart-define-from-file=config/render.json
```

The APK is at build/app/outputs/flutter-apk/app-release.apk. Test restricted roles and write actions only with isolated test records. iOS needs separate verification on macOS with Xcode.
