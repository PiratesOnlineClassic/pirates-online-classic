#import <UIKit/UIKit.h>

// Blocks the (main-thread) Python boot in a nested run loop until the player
// answers, so UIKit keeps drawing and handling touches meanwhile.
static NSString *POCLoginAnswer;

static UIViewController *POCTopViewController(void) {
    for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if (![scene isKindOfClass:[UIWindowScene class]]) continue;
        for (UIWindow *window in ((UIWindowScene *)scene).windows) {
            UIViewController *controller = window.rootViewController;
            while (controller.presentedViewController) controller = controller.presentedViewController;
            if (controller) return controller;
        }
    }
    return nil;
}

__attribute__((used, visibility("default")))
const char *POCIOSPromptLogin(const char *title, const char *message, const char *username) {
    NSCAssert(NSThread.isMainThread, @"Login prompt must run on UIKit's main thread");
    UIViewController *controller = nil;
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:10];
    while (!(controller = POCTopViewController()) && deadline.timeIntervalSinceNow > 0) {
        [NSRunLoop.mainRunLoop runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    }
    if (!controller) return NULL;

    UIAlertController *alert = [UIAlertController
        alertControllerWithTitle:[NSString stringWithUTF8String:title]
        message:[NSString stringWithUTF8String:message]
        preferredStyle:UIAlertControllerStyleAlert];
    [alert addTextFieldWithConfigurationHandler:^(UITextField *field) {
        field.placeholder = @"Username or email";
        field.text = [NSString stringWithUTF8String:username];
        field.textContentType = UITextContentTypeUsername;
        field.autocapitalizationType = UITextAutocapitalizationTypeNone;
        field.autocorrectionType = UITextAutocorrectionTypeNo;
    }];
    [alert addTextFieldWithConfigurationHandler:^(UITextField *field) {
        field.placeholder = @"Password";
        field.secureTextEntry = YES;
        field.textContentType = UITextContentTypePassword;
    }];
    __block BOOL answered = NO;
    __block NSDictionary *answer = nil;
    [alert addAction:[UIAlertAction actionWithTitle:@"Create Account" style:UIAlertActionStyleDefault
        handler:^(UIAlertAction *action) {
            answer = @{@"action": @"register"};
            answered = YES;
        }]];
    UIAlertAction *signIn = [UIAlertAction actionWithTitle:@"Sign In" style:UIAlertActionStyleDefault
        handler:^(UIAlertAction *action) {
            answer = @{@"action": @"login",
                       @"username": alert.textFields[0].text ?: @"",
                       @"password": alert.textFields[1].text ?: @""};
            answered = YES;
        }];
    [alert addAction:signIn];
    alert.preferredAction = signIn;
    [controller presentViewController:alert animated:YES completion:nil];
    while (!answered) {
        [NSRunLoop.mainRunLoop runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    }
    NSData *json = [NSJSONSerialization dataWithJSONObject:answer options:0 error:nil];
    POCLoginAnswer = [[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding];
    return POCLoginAnswer.UTF8String;
}

// Shows title/message with the given buttons; returns the index tapped, or -1 with no window.
__attribute__((used, visibility("default")))
int POCIOSAlert(const char *title, const char *message, const char *buttonsJSON) {
    NSCAssert(NSThread.isMainThread, @"Alerts must run on UIKit's main thread");
    UIViewController *controller = POCTopViewController();
    NSArray *buttons = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:buttonsJSON
        length:strlen(buttonsJSON)] options:0 error:nil];
    if (!controller || ![buttons isKindOfClass:[NSArray class]] || buttons.count == 0) return -1;
    UIAlertController *alert = [UIAlertController
        alertControllerWithTitle:[NSString stringWithUTF8String:title]
        message:[NSString stringWithUTF8String:message]
        preferredStyle:UIAlertControllerStyleAlert];
    __block int chosen = -1;
    [buttons enumerateObjectsUsingBlock:^(NSString *name, NSUInteger index, BOOL *stop) {
        UIAlertAction *action = [UIAlertAction actionWithTitle:name style:UIAlertActionStyleDefault
            handler:^(UIAlertAction *tapped) { chosen = (int)index; }];
        [alert addAction:action];
        if (index == 0) alert.preferredAction = action;
    }];
    [controller presentViewController:alert animated:YES completion:nil];
    while (chosen < 0) {
        [NSRunLoop.mainRunLoop runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    }
    return chosen;
}

__attribute__((used, visibility("default")))
void POCIOSOpenURL(const char *url) {
    NSURL *target = [NSURL URLWithString:[NSString stringWithUTF8String:url]];
    if (target) [UIApplication.sharedApplication openURL:target options:@{} completionHandler:nil];
}
