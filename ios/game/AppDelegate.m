#import "AppDelegate.h"
#import "SceneDelegate.h"
#import <Python/Python.h>
#import "IOSKeyboard.inc"
#import "IOSLogin.inc"

__attribute__((used, visibility("default")))
int POCIOSApplicationIsActive(void) {
    return UIApplication.sharedApplication.applicationState == UIApplicationStateActive;
}

@implementation AppDelegate

- (void)runPythonGame {
    PyPreConfig preconfig;
    PyConfig config;
    PyPreConfig_InitIsolatedConfig(&preconfig);
    PyConfig_InitIsolatedConfig(&config);
    preconfig.utf8_mode = 1;
    config.use_system_logger = 1;
    config.buffered_stdio = 0;
    config.write_bytecode = 0;
    config.install_signal_handlers = 0;

    PyStatus status = Py_PreInitialize(&preconfig);
    if (PyStatus_Exception(status)) {
        NSLog(@"Python pre-initialization failed: %s", status.err_msg);
        PyConfig_Clear(&config);
        return;
    }

    NSString *resources = [[NSBundle mainBundle] resourcePath];
    setenv("POC_IOS_APP_RESOURCES", resources.UTF8String, 1);
    NSString *home = [resources stringByAppendingPathComponent:@"python"];
    wchar_t *wideHome = Py_DecodeLocale(home.UTF8String, NULL);
    if (wideHome == NULL) {
        NSLog(@"Unable to decode Python home");
        PyConfig_Clear(&config);
        return;
    }
    status = PyConfig_SetString(&config, &config.home, wideHome);
    PyMem_RawFree(wideHome);
    if (PyStatus_Exception(status)) {
        NSLog(@"Python home configuration failed: %s", status.err_msg);
        PyConfig_Clear(&config);
        return;
    }
    status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {
        NSLog(@"Python initialization failed: %s", status.err_msg);
        return;
    }

    const char *code =
        "import os, runpy, sys\n"
        "root = os.environ['POC_IOS_APP_RESOURCES']\n"
        "sys.path.insert(0, os.path.join(root, 'app_packages'))\n"
        "runpy.run_path(os.path.join(root, 'app', 'ios_game_boot.py'), "
        "run_name='__main__')\n";
    NSLog(@"IOS_GAME_PYTHON_START");
    int result = PyRun_SimpleString(code);
    Py_Finalize();
    NSLog(result == 0 ? @"IOS_GAME_PYTHON_RETURNED" : @"IOS_GAME_PYTHON_FAILED");
}

- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)launchOptions {
    // The game never returns and pumps the run loop itself. Start it from a run
    // loop timer, not a main-queue block: GCD will not drain the main queue while
    // one of its blocks is running, which leaves alerts and the keyboard inert.
    [self performSelector:@selector(runPythonGame) withObject:nil afterDelay:1.0];
    return YES;
}

- (UISceneConfiguration *)application:(UIApplication *)application configurationForConnectingSceneSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    UISceneConfiguration *configuration = [[UISceneConfiguration alloc] initWithName:@"Default Configuration" sessionRole:session.role];
    configuration.delegateClass = [SceneDelegate class];
    return configuration;
}

- (void)application:(UIApplication *)application didDiscardSceneSessions:(NSSet<UISceneSession *> *)sceneSessions {
}

@end
