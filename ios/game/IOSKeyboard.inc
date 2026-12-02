#import <UIKit/UIKit.h>

// UIKit owns composition/selection; only committed Unicode crosses into Panda.
@interface POCKeyboard : NSObject <UITextFieldDelegate>
@property(nonatomic, strong) UIView *bar;
@property(nonatomic, strong) UITextField *field;
@property(nonatomic, strong) NSMutableArray *events;
@property(nonatomic) unsigned long long session;
@property(nonatomic) BOOL changingFocus;
@end

@implementation POCKeyboard
- (instancetype)init {
    if ((self = [super init])) {
        _events = [NSMutableArray array];
        [[NSNotificationCenter defaultCenter] addObserver:self
            selector:@selector(interrupted:) name:UIApplicationWillResignActiveNotification object:nil];
    }
    return self;
}
- (void)enqueue:(NSString *)kind {
    if (!self.session) return;
    NSMutableDictionary *event = [@{@"session": @(self.session), @"kind": kind} mutableCopy];
    if ([kind isEqualToString:@"edit"]) {
        event[@"text"] = self.field.text ?: @"";
    }
    [self.events addObject:event];
}
- (void)changed:(UITextField *)field {
    if (!field.markedTextRange) [self enqueue:@"edit"];
}
- (void)done {
    [self.field resignFirstResponder];
}
- (void)interrupted:(NSNotification *)notification {
    [self done];
}
- (BOOL)textFieldShouldReturn:(UITextField *)field {
    if (field.markedTextRange) return NO;
    [self enqueue:@"submit"];
    self.changingFocus = YES;
    [field resignFirstResponder];
    self.changingFocus = NO;
    return NO;
}
- (void)textFieldDidEndEditing:(UITextField *)field {
    if (!self.changingFocus) [self enqueue:@"dismiss"];
}
- (void)showSession:(unsigned long long)session text:(NSString *)text obscured:(BOOL)obscured {
    NSAssert(NSThread.isMainThread, @"Keyboard must run on UIKit's main thread");
    if (session == 0) {
        self.changingFocus = YES;
        [self.field resignFirstResponder];
        [self.bar removeFromSuperview];
        self.changingFocus = NO;
        self.session = 0;
        return;
    }
    BOOL newSession = self.session != session;
    if (newSession) {
        UIWindow *window = nil;
        for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
            if (scene.activationState != UISceneActivationStateForegroundActive ||
                ![scene isKindOfClass:UIWindowScene.class]) continue;
            for (UIWindow *candidate in ((UIWindowScene *)scene).windows) {
                if (candidate.isKeyWindow) window = candidate;
            }
        }
        if (!window || UIApplication.sharedApplication.applicationState != UIApplicationStateActive) return;
        self.changingFocus = YES;
        [self.field resignFirstResponder];
        [self.bar removeFromSuperview];
        self.session = session;
        self.bar = [[UIView alloc] initWithFrame:CGRectZero];
        self.bar.backgroundColor = UIColor.secondarySystemBackgroundColor;
        self.bar.translatesAutoresizingMaskIntoConstraints = NO;
        self.field = [[UITextField alloc] initWithFrame:CGRectZero];
        self.field.translatesAutoresizingMaskIntoConstraints = NO;
        self.field.delegate = self;
        self.field.borderStyle = UITextBorderStyleRoundedRect;
        self.field.accessibilityLabel = @"Game text input";
        self.field.autocorrectionType = UITextAutocorrectionTypeNo;
        self.field.spellCheckingType = UITextSpellCheckingTypeNo;
        self.field.autocapitalizationType = UITextAutocapitalizationTypeNone;
        self.field.smartQuotesType = UITextSmartQuotesTypeNo;
        self.field.smartDashesType = UITextSmartDashesTypeNo;
        self.field.returnKeyType = UIReturnKeyDone;
        self.field.secureTextEntry = obscured;
        [self.field addTarget:self action:@selector(changed:) forControlEvents:UIControlEventEditingChanged];
        UIButton *done = [UIButton buttonWithType:UIButtonTypeSystem];
        done.translatesAutoresizingMaskIntoConstraints = NO;
        [done setTitle:@"Hide" forState:UIControlStateNormal];
        done.accessibilityLabel = @"Dismiss keyboard without submitting";
        [done addTarget:self action:@selector(done) forControlEvents:UIControlEventTouchUpInside];
        [self.bar addSubview:self.field];
        [self.bar addSubview:done];
        [window addSubview:self.bar];
        [NSLayoutConstraint activateConstraints:@[
            [self.bar.leadingAnchor constraintEqualToAnchor:window.safeAreaLayoutGuide.leadingAnchor],
            [self.bar.trailingAnchor constraintEqualToAnchor:window.safeAreaLayoutGuide.trailingAnchor],
            [self.bar.topAnchor constraintEqualToAnchor:window.safeAreaLayoutGuide.topAnchor],
            [self.bar.heightAnchor constraintEqualToConstant:48],
            [self.field.leadingAnchor constraintEqualToAnchor:self.bar.leadingAnchor constant:8],
            [self.field.centerYAnchor constraintEqualToAnchor:self.bar.centerYAnchor],
            [self.field.trailingAnchor constraintEqualToAnchor:done.leadingAnchor constant:-8],
            [done.trailingAnchor constraintEqualToAnchor:self.bar.trailingAnchor constant:-8],
            [done.centerYAnchor constraintEqualToAnchor:self.bar.centerYAnchor],
            [done.widthAnchor constraintEqualToConstant:52],
        ]];
        self.field.text = text;
        if (![self.field becomeFirstResponder]) [self enqueue:@"dismiss"];
        self.changingFocus = NO;
    } else if (!self.field.markedTextRange && ![self.field.text isEqualToString:text]) {
        self.field.text = text;
    }
}
@end

static POCKeyboard *keyboard;

__attribute__((used, visibility("default")))
void POCIOSKeyboardSync(unsigned long long session, const char *text, int obscured) {
    if (!keyboard) keyboard = [[POCKeyboard alloc] init];
    [keyboard showSession:session text:text ? [NSString stringWithUTF8String:text] : @"" obscured:obscured != 0];
}

// Returned bytes remain valid until the next drain; no Python callbacks inside UIKit.
__attribute__((used, visibility("default")))
const char *POCIOSKeyboardDrain(void) {
    static NSData *data;
    data = [NSJSONSerialization dataWithJSONObject:keyboard.events ?: @[] options:0 error:nil];
    [keyboard.events removeAllObjects];
    static NSMutableData *terminated;
    terminated = [data mutableCopy];
    [terminated appendBytes:"" length:1];
    return terminated.bytes;
}
