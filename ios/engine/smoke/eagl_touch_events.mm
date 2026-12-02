#include "eaglGraphicsWindow.h"
#include "mouseAndKeyboard.h"
#include "mouseButton.h"
#include "dataNodeTransmit.h"
#include "eventQueue.h"
#include "dataGraphTraverser.h"
#include "mouseWatcher.h"
#include "pgButton.h"
#include <cmath>
#include <cstdio>
#include <vector>

// These are ordinary NSObject stand-ins, NOT real or injected UIKit touches.
@interface SyntheticTouch : NSObject
@property CGPoint point;
- (CGPoint)locationInView:(UIView *)view;
@end
@implementation SyntheticTouch
- (instancetype)init {
  if ((self = [super init])) {
    self.point = CGPointMake(10, 20);
  }
  return self;
}
- (CGPoint)locationInView:(UIView *)view {
  return self.point;
}
@end

static NSSet<UITouch *> *touches(SyntheticTouch *touch) {
  return [NSSet setWithObject:(UITouch *)touch];
}

class WindowProbe : public EAGLGraphicsWindow {
public:
  WindowProbe(bool nonzero_primary = false) :
    EAGLGraphicsWindow(nullptr, nullptr, "touch-probe", FrameBufferProperties(),
                       WindowProperties(), 0, nullptr, nullptr) {
    if (nonzero_primary) {
      [_touchIDPool removeObject:@0];
    }
    // A plain UIView supplies a real layer scale, not a graphics context.
    _view = (PandaEAGLView *)[[UIView alloc] initWithFrame:CGRectMake(0, 0, 200, 300)];
    _view.layer.contentsScale = 2;
    _input->enable_pointer_events();
  }

  int begin(SyntheticTouch *touch) {
    touches_began(touches(touch));
    NSNumber *id = [_touchIDs objectForKey:(UITouch *)touch];
    return id == nil ? -1 : [id intValue];
  }

  // MouseAndKeyboard's emulated mouse position comes from this accessor.
  PointerData mouse_pointer() const {
    return ((const GraphicsWindowInputDevice *)_input.p())->get_pointer();
  }
  bool mouse_in_window() const { return _input->get_pointer_in_window(); }
  // MouseAndKeyboard only reports a size once the view has laid out.
  void set_pixel_size(int width, int height) { _properties.set_size(width, height); }

  bool primary_is(SyntheticTouch *touch) const {
    return _primary_touch == (UITouch *)touch;
  }
  size_t free_ids() const { return [_touchIDPool count]; }
  GraphicsWindowInputDevice *input() const { return _input; }
  void close() { close_window(); }
};

struct TouchEvent {
  std::string name;
  int id;
  double x;
  double y;
  bool typed;
};

static std::vector<TouchEvent> drain_touch_events() {
  std::vector<TouchEvent> result;
  EventQueue *queue = EventQueue::get_global_event_queue();
  while (!queue->is_queue_empty()) {
    CPT_Event event = queue->dequeue_event();
    if (event->get_name().find("poc-touch-") != 0) {
      continue;
    }
    bool typed = event->get_num_parameters() == 3 &&
      event->get_parameter(0).is_int() &&
      event->get_parameter(1).is_double() &&
      event->get_parameter(2).is_double();
    result.push_back({event->get_name(),
      typed ? event->get_parameter(0).get_int_value() : -1,
      typed ? event->get_parameter(1).get_double_value() : 0,
      typed ? event->get_parameter(2).get_double_value() : 0, typed});
  }
  return result;
}

static bool matches(const TouchEvent &event, const char *name, int id,
                    double x, double y) {
  return event.typed && event.name == name && event.id == id &&
    std::abs(event.x - x) < 0.0001 && std::abs(event.y - y) < 0.0001;
}

struct Frame {
  int down = 0;
  int up = 0;
  int pointer_count = 0;
  bool ended = false;
  std::vector<TouchEvent> touches;
};

class MouseProbe : public MouseAndKeyboard {
public:
  MouseProbe(GraphicsWindow *window) : MouseAndKeyboard(window, 0, "mouse-probe") {}

  Frame frame() {
    DataNodeTransmit output;
    do_transmit_data(nullptr, DataNodeTransmit(), output);
    Frame result;
    for (int wire = 0; wire < get_num_outputs(); ++wire) {
      if (!output.has_data(wire)) {
        continue;
      }
      TypedWritableReferenceCount *data = output.get_data(wire).get_ptr();
      if (data->is_of_type(ButtonEventList::get_class_type())) {
        ButtonEventList *buttons = (ButtonEventList *)data;
        for (int i = 0; i < buttons->get_num_events(); ++i) {
          const ButtonEvent &event = buttons->get_event(i);
          if (event._button == MouseButton::one()) {
            result.down += event._type == ButtonEvent::T_down;
            result.up += event._type == ButtonEvent::T_up;
          }
        }
      } else if (data->is_of_type(PointerEventList::get_class_type())) {
        PointerEventList *events = (PointerEventList *)data;
        result.pointer_count = events->get_num_events();
        if (result.pointer_count > 0) {
          // A cancelled primary first moves off-window, then ends.
          const PointerData &pointer =
            events->get_event(result.pointer_count - 1)._data;
          result.ended = pointer.get_phase() == PointerPhase::ended &&
                         pointer.get_pressure() == 0;
        }
      }
    }
    result.touches = drain_touch_events();
    return result;
  }
};

static bool primary_cancel() {
  PT(WindowProbe) window = new WindowProbe(true);
  MouseProbe mouse(window);
  SyntheticTouch *touch = [SyntheticTouch new];
  int id = window->begin(touch);
  Frame pressed = mouse.frame();
  window->touches_cancelled(touches(touch));
  Frame released = mouse.frame();
  bool clean = id != 0 && id >= 0 && pressed.down == 1 && released.up == 1 &&
    released.ended && window->primary_is(nil) && window->free_ids() == 4 &&
    released.touches.size() == 1 &&
    matches(released.touches[0], "poc-touch-cancel", id, 20, 40);
  std::printf("PANDA_IOS_EAGL_PRIMARY_CANCEL id=%d down=%d up=%d ended=%d clean=%d\n",
              id, pressed.down, released.up, released.ended, clean);

  window->touches_cancelled(touches(touch));
  window->touches_ended(touches(touch));
  window->touches_moved(touches(touch));
  Frame duplicate = mouse.frame();
  bool ignored = duplicate.pointer_count == 0 && duplicate.up == 0 &&
                 duplicate.touches.empty() && window->free_ids() == 4;
  window->begin(touch);
  Frame recovered = mouse.frame();
  bool primary_recovered = recovered.down == 1 && window->primary_is(touch);
  window->touches_ended(touches(touch));
  Frame normal_release = mouse.frame();
  bool normal_ok = normal_release.up == 1 && normal_release.ended &&
                   window->primary_is(nil) && window->free_ids() == 4 &&
                   normal_release.touches.size() == 1 &&
                   normal_release.touches[0].name == "poc-touch-end";
  std::printf("PANDA_IOS_EAGL_RECOVERY duplicate_ignored=%d next_primary=%d normal_release=%d\n",
              ignored, primary_recovered, normal_ok);
  return clean && ignored && primary_recovered && normal_ok;
}

static bool secondary_cancel() {
  PT(WindowProbe) window = new WindowProbe(true);
  MouseProbe mouse(window);
  SyntheticTouch *primary = [SyntheticTouch new];
  SyntheticTouch *secondary = [SyntheticTouch new];
  int primary_id = window->begin(primary);
  int secondary_id = window->begin(secondary);
  mouse.frame();
  window->touches_cancelled(touches(secondary));
  Frame frame = mouse.frame();
  const PointerData &first = window->input()->get_pointer(primary_id);
  const PointerData &second = window->input()->get_pointer(secondary_id);
  bool preserved = window->primary_is(primary) && first.get_pressure() == 1 &&
    second.get_pressure() == 0 && second.get_phase() == PointerPhase::ended &&
    !second.get_primary() && frame.up == 0 && window->free_ids() == 3;
  secondary_id = window->begin(secondary);
  mouse.frame();
  window->touches_cancelled(touches(primary));
  bool released = mouse.frame().up == 1 && window->primary_is(nil) &&
    window->input()->get_pointer(secondary_id).get_pressure() == 1 &&
    !window->input()->get_pointer(secondary_id).get_primary() &&
    window->free_ids() == 3;
  SyntheticTouch *replacement = [SyntheticTouch new];
  window->begin(replacement);
  bool reacquired = mouse.frame().down == 1 && window->primary_is(replacement);
  window->touches_cancelled(touches(secondary));
  reacquired = mouse.frame().up == 0 && window->primary_is(replacement) && reacquired;
  window->touches_cancelled(touches(replacement));
  reacquired = mouse.frame().up == 1 && window->free_ids() == 4 && reacquired;
  std::printf("PANDA_IOS_EAGL_SECONDARY_CANCEL preserves_primary=%d primary_later_released=%d new_primary=%d\n",
              preserved, released, reacquired);
  return preserved && released && reacquired;
}

static bool exhausted_pool() {
  PT(WindowProbe) window = new WindowProbe;
  MouseProbe mouse(window);
  NSMutableArray<SyntheticTouch *> *active = [NSMutableArray array];
  for (int i = 0; i < 5; ++i) {
    SyntheticTouch *touch = [SyntheticTouch new];
    [active addObject:touch];
    window->begin(touch);
  }
  mouse.frame();
  SyntheticTouch *extra = [SyntheticTouch new];
  window->touches_began(touches(active[0]));
  window->touches_began(touches(extra));
  window->touches_moved(touches(extra));
  window->touches_cancelled(touches(extra));
  window->touches_ended(touches(extra));
  Frame ignored = mouse.frame();
  bool untouched = window->free_ids() == 0 && window->primary_is(active[0]) &&
                   ignored.pointer_count == 0 && ignored.up == 0 &&
                   ignored.touches.empty();
  NSSet<UITouch *> *all = (NSSet<UITouch *> *)[NSSet setWithArray:active];
  window->touches_cancelled(all);
  Frame released = mouse.frame();
  bool all_released = window->free_ids() == 5 && window->primary_is(nil) &&
                      released.up == 1 && released.touches.size() == 5;
  for (const TouchEvent &event : released.touches) {
    all_released = event.name == "poc-touch-cancel" && event.typed && all_released;
  }
  window->touches_cancelled(all);
  window->touches_ended(all);
  Frame duplicate = mouse.frame();
  bool idempotent = window->free_ids() == 5 && duplicate.pointer_count == 0 &&
                    duplicate.up == 0 && duplicate.touches.empty();
  std::printf("PANDA_IOS_EAGL_POOL exhausted_ignored=%d all_released=%d duplicate_ignored=%d\n",
              untouched, all_released, idempotent);
  return untouched && all_released && idempotent;
}

static bool ordered_multitouch() {
  PT(WindowProbe) window = new WindowProbe;
  MouseProbe mouse(window);
  SyntheticTouch *primary = [SyntheticTouch new];
  SyntheticTouch *secondary = [SyntheticTouch new];
  primary.point = CGPointMake(10.25, 20.5);
  secondary.point = CGPointMake(100.5, 120.25);
  int a = window->begin(primary);
  int b = window->begin(secondary);
  window->touches_began(touches(primary));  // Duplicate must not add an event.
  primary.point = CGPointMake(11.5, 22.25);
  secondary.point = CGPointMake(101.25, 122.5);
  window->touches_moved(touches(primary));
  window->touches_moved(touches(secondary));
  // Release coordinates must come from this callback, not the last move.
  secondary.point = CGPointMake(110.75, 130.5);
  window->touches_ended(touches(secondary));
  primary.point = CGPointMake(12.75, 23.5);
  window->touches_cancelled(touches(primary));
  // The bridge must not depend on MouseAndKeyboard traversal to emit events.
  std::vector<TouchEvent> events = drain_touch_events();
  Frame frame = mouse.frame();
  bool ordered = a != b && events.size() == 6 &&
    matches(events[0], "poc-touch-begin", a, 20.5, 41) &&
    matches(events[1], "poc-touch-begin", b, 201, 240.5) &&
    matches(events[2], "poc-touch-move", a, 23, 44.5) &&
    matches(events[3], "poc-touch-move", b, 202.5, 245) &&
    matches(events[4], "poc-touch-end", b, 221.5, 261) &&
    matches(events[5], "poc-touch-cancel", a, 25.5, 47);
  bool legacy = frame.down == 1 && frame.up == 1;
  window->touches_moved(touches(primary));
  window->touches_ended(touches(secondary));
  Frame unknown = mouse.frame();
  bool safe = unknown.touches.empty() && unknown.pointer_count == 0;
  int reused = window->begin(secondary);
  Frame reused_frame = mouse.frame();
  bool reuse = reused_frame.down == 1 && reused_frame.touches.size() == 1 &&
    matches(reused_frame.touches[0], "poc-touch-begin", reused, 221.5, 261);
  window->touches_ended(touches(secondary));
  reuse = mouse.frame().up == 1 && reuse;
  std::printf("PANDA_IOS_EAGL_MULTITOUCH ordered_payload=%d primary_mouse=%d unknown_safe=%d reuse=%d\n",
              ordered, legacy, safe, reuse);
  return ordered && legacy && safe && reuse;
}

static bool window_lifetime() {
  SyntheticTouch *touch = [SyntheticTouch new];
  PT(WindowProbe) first = new WindowProbe;
  PT(WindowProbe) second = new WindowProbe;
  MouseProbe first_mouse(first);
  MouseProbe second_mouse(second);
  int a = first->begin(touch);
  int b = second->begin(touch);
  bool independent = a >= 0 && b >= 0 && drain_touch_events().size() == 2;
  first_mouse.frame();
  second_mouse.frame();
  first->close();
  Frame closed = first_mouse.frame();
  bool cancelled = closed.up == 1 && closed.touches.size() == 1 &&
    matches(closed.touches[0], "poc-touch-cancel", a, 20, 40) &&
    second->primary_is(touch) && second->free_ids() == 4;
  first->close();
  bool idempotent = first_mouse.frame().touches.empty();
  second->touches_ended(touches(touch));
  second_mouse.frame();
  __weak SyntheticTouch *weak_touch;
  @autoreleasepool {
    PT(WindowProbe) dying = new WindowProbe;
    SyntheticTouch *active = [SyntheticTouch new];
    weak_touch = active;
    dying->begin(active);
    drain_touch_events();
    active = nil;
    // The per-window map retains active touches until release/destruction.
    independent = weak_touch != nil && independent;
    dying.clear();
  }
  std::vector<TouchEvent> destroyed = drain_touch_events();
  bool no_leak = weak_touch == nil && destroyed.size() == 1 &&
    destroyed[0].name == "poc-touch-cancel";
  std::printf("PANDA_IOS_EAGL_LIFETIME window_local=%d close_cancel=%d close_idempotent=%d no_touch_leak=%d\n",
              independent, cancelled, idempotent, no_leak);
  return independent && cancelled && idempotent && no_leak;
}

static bool primary_mouse_pointer() {
  PT(WindowProbe) window = new WindowProbe;
  MouseProbe mouse(window);
  SyntheticTouch *primary = [SyntheticTouch new];
  SyntheticTouch *secondary = [SyntheticTouch new];
  secondary.point = CGPointMake(150, 250);
  int a = window->begin(primary);
  int b = window->begin(secondary);
  secondary.point = CGPointMake(160, 260);
  window->touches_moved(touches(secondary));
  Frame pressed = mouse.frame();
  PointerData pointer = window->mouse_pointer();
  bool follows = a == 0 && b > 0 && pressed.down == 1 &&
    pressed.pointer_count == 1 && window->mouse_in_window() &&
    pointer.get_id() == 0 && pointer.get_x() == 20 && pointer.get_y() == 40;
  window->touches_ended(touches(primary));
  Frame lifted = mouse.frame();
  SyntheticTouch *next = [SyntheticTouch new];
  next.point = CGPointMake(50, 60);
  int c = window->begin(next);
  Frame repressed = mouse.frame();
  pointer = window->mouse_pointer();
  bool handoff = lifted.up == 1 && c == 0 && repressed.down == 1 &&
    window->primary_is(next) && pointer.get_x() == 100 && pointer.get_y() == 120 &&
    pointer.get_pressure() == 1;
  window->touches_ended(touches(secondary));
  window->touches_ended(touches(next));
  mouse.frame();
  std::printf("PANDA_IOS_EAGL_PRIMARY_MOUSE primary_id=%d follows_primary=%d new_primary_handoff=%d\n",
              a, follows, handoff);
  return follows && handoff;
}

static bool resign_active() {
  PT(WindowProbe) window = new WindowProbe;
  MouseProbe mouse(window);
  SyntheticTouch *primary = [SyntheticTouch new];
  SyntheticTouch *secondary = [SyntheticTouch new];
  int a = window->begin(primary);
  int b = window->begin(secondary);
  mouse.frame();
  [NSNotificationCenter.defaultCenter
    postNotificationName:UIApplicationWillResignActiveNotification object:nil];
  Frame cancelled = mouse.frame();
  bool released = cancelled.up == 1 && window->free_ids() == 5 &&
    window->primary_is(nil) && cancelled.touches.size() == 2;
  bool seen_a = false, seen_b = false;
  for (const TouchEvent &event : cancelled.touches) {
    released = event.typed && event.name == "poc-touch-cancel" && released;
    seen_a = seen_a || event.id == a;
    seen_b = seen_b || event.id == b;
  }
  released = released && seen_a && seen_b;
  // UIKit may still deliver the original fingers' later callbacks.
  window->touches_moved(touches(secondary));
  window->touches_ended(touches(primary));
  window->touches_cancelled(touches(secondary));
  Frame late = mouse.frame();
  bool late_ignored = late.touches.empty() && late.up == 0 && late.pointer_count == 0;
  [NSNotificationCenter.defaultCenter
    postNotificationName:UIApplicationWillResignActiveNotification object:nil];
  bool idle_safe = mouse.frame().touches.empty();
  window.clear();
  // A destroyed window must have unregistered its observer.
  [NSNotificationCenter.defaultCenter
    postNotificationName:UIApplicationWillResignActiveNotification object:nil];
  bool unregistered = drain_touch_events().empty();
  std::printf("PANDA_IOS_EAGL_RESIGN_ACTIVE cancelled=%d late_ignored=%d idle_safe=%d unregistered=%d\n",
              released, late_ignored, idle_safe, unregistered);
  return released && late_ignored && idle_safe && unregistered;
}

// Drives the real MouseAndKeyboard -> MouseWatcher -> PGButton path.
struct ButtonRig {
  PT(WindowProbe) window = new WindowProbe;
  PT(PandaNode) root = new PandaNode("data");
  PT(MouseAndKeyboard) mouse;
  PT(MouseWatcher) watcher = new MouseWatcher("watcher");
  PT(PGButton) button = new PGButton("button");
  int clicks = 0;

  ButtonRig() {
    window->set_pixel_size(400, 600);
    mouse = new MouseAndKeyboard(window, 0, "mouse");
    root->add_child(mouse);
    mouse->add_child(watcher);
    // Window centre: points (100, 150), pixels (200, 300).
    button->get_region()->set_frame(-0.2f, 0.2f, -0.2f, 0.2f);
    watcher->add_region(button->get_region());
  }

  void frame() {
    DataGraphTraverser traverser;
    traverser.traverse(root);
    std::string click = button->get_click_event(MouseButton::one());
    EventQueue *queue = EventQueue::get_global_event_queue();
    while (!queue->is_queue_empty()) {
      clicks += queue->dequeue_event()->get_name() == click;
    }
  }

  bool held() {
    return watcher->is_button_down(MouseButton::one()) &&
      watcher->get_over_region() == button->get_region() &&
      button->get_state() == PGButton::S_depressed;
  }

  bool released_without_hover() {
    return !watcher->is_button_down(MouseButton::one()) &&
      watcher->get_over_region() == nullptr &&
      button->get_state() == PGButton::S_ready;
  }
};

static SyntheticTouch *button_touch() {
  SyntheticTouch *touch = [SyntheticTouch new];
  touch.point = CGPointMake(100, 150);
  return touch;
}

static bool cancelled_button() {
  ButtonRig tap;
  SyntheticTouch *touch = button_touch();
  tap.window->begin(touch);
  tap.frame();
  bool tap_held = tap.held();
  tap.window->touches_ended(touches(touch));
  tap.frame();
  // Control: the same rig does click on a normal release.
  bool control = tap_held && tap.clicks == 1 &&
    tap.button->get_state() == PGButton::S_rollover;

  ButtonRig uikit;
  SyntheticTouch *primary = button_touch();
  SyntheticTouch *secondary = [SyntheticTouch new];
  secondary.point = CGPointMake(20, 30);
  uikit.window->begin(primary);
  int second = uikit.window->begin(secondary);
  uikit.frame();
  bool uikit_held = uikit.held();
  uikit.window->touches_cancelled(touches(primary));
  uikit.frame();
  const PointerData &kept = uikit.window->input()->get_pointer(second);
  bool uikit_ok = uikit_held && uikit.clicks == 0 &&
    uikit.released_without_hover() && kept.get_pressure() == 1 &&
    kept.get_x() == 40 && kept.get_y() == 60;
  // The surviving secondary must not drive the mouse or click on release.
  uikit.window->touches_ended(touches(secondary));
  uikit.frame();
  uikit_ok = uikit_ok && uikit.clicks == 0;

  ButtonRig focus;
  SyntheticTouch *held = button_touch();
  focus.window->begin(held);
  focus.frame();
  bool focus_held = focus.held();
  [NSNotificationCenter.defaultCenter
    postNotificationName:UIApplicationWillResignActiveNotification object:nil];
  focus.frame();
  bool focus_ok = focus_held && focus.clicks == 0 && focus.released_without_hover();
  // A later tap still clicks normally.
  SyntheticTouch *again = button_touch();
  focus.window->begin(again);
  focus.frame();
  focus.window->touches_ended(touches(again));
  focus.frame();
  bool recovered = focus.clicks == 1;
  std::printf("PANDA_IOS_EAGL_PGBUTTON_CANCEL control_click=%d uikit_cancel_no_click=%d resign_no_click=%d next_tap_clicks=%d\n",
              control, uikit_ok, focus_ok, recovered);
  return control && uikit_ok && focus_ok && recovered;
}

static bool quick_button_tap() {
  ButtonRig rig;
  SyntheticTouch *touch = button_touch();
  rig.window->begin(touch);
  rig.window->touches_ended(touches(touch));
  rig.frame();
  bool clicked = rig.clicks == 1;
  std::printf("PANDA_IOS_EAGL_PGBUTTON_QUICK_TAP clicked=%d\n", clicked);
  return clicked;
}

static bool consecutive_button_taps() {
  ButtonRig rig;
  rig.button->get_region()->set_frame(-0.7f, -0.3f, -0.2f, 0.2f);
  PT(PGButton) right = new PGButton("right-button");
  right->get_region()->set_frame(0.3f, 0.7f, -0.2f, 0.2f);
  rig.watcher->add_region(right->get_region());
  SyntheticTouch *left_touch = [SyntheticTouch new];
  left_touch.point = CGPointMake(50, 150);
  SyntheticTouch *right_touch = [SyntheticTouch new];
  right_touch.point = CGPointMake(150, 150);
  rig.window->begin(left_touch);
  rig.window->touches_ended(touches(left_touch));
  rig.window->begin(right_touch);
  rig.window->touches_ended(touches(right_touch));

  DataGraphTraverser traverser;
  traverser.traverse(rig.root);
  std::string left_click = rig.button->get_click_event(MouseButton::one());
  std::string right_click = right->get_click_event(MouseButton::one());
  int left_clicks = 0, right_clicks = 0;
  EventQueue *queue = EventQueue::get_global_event_queue();
  while (!queue->is_queue_empty()) {
    std::string name = queue->dequeue_event()->get_name();
    left_clicks += name == left_click;
    right_clicks += name == right_click;
  }
  bool ordered = left_clicks == 1 && right_clicks == 1;
  std::printf("PANDA_IOS_EAGL_CONSECUTIVE_TAPS left=%d right=%d ordered=%d\n",
              left_clicks, right_clicks, ordered);
  return ordered;
}

int main() {
  @autoreleasepool {
    bool ok = true;
    @try { ok = primary_cancel() && ok; }
    @catch (NSException *exception) {
      std::printf("PANDA_IOS_EAGL_PRIMARY_EXCEPTION %s\n", [[exception name] UTF8String]);
      ok = false;
    }
    @try { ok = secondary_cancel() && ok; }
    @catch (NSException *exception) { ok = false; }
    @try { ok = exhausted_pool() && ok; }
    @catch (NSException *exception) {
      std::printf("PANDA_IOS_EAGL_POOL_EXCEPTION %s\n", [[exception name] UTF8String]);
      ok = false;
    }
    @try { ok = ordered_multitouch() && ok; }
    @catch (NSException *exception) {
      std::printf("PANDA_IOS_EAGL_MULTITOUCH_EXCEPTION %s\n", [[exception name] UTF8String]);
      ok = false;
    }
    @try { ok = window_lifetime() && ok; }
    @catch (NSException *exception) {
      std::printf("PANDA_IOS_EAGL_LIFETIME_EXCEPTION %s\n", [[exception name] UTF8String]);
      ok = false;
    }
    @try { ok = primary_mouse_pointer() && ok; }
    @catch (NSException *exception) {
      std::printf("PANDA_IOS_EAGL_PRIMARY_MOUSE_EXCEPTION %s\n", [[exception name] UTF8String]);
      ok = false;
    }
    @try { ok = resign_active() && ok; }
    @catch (NSException *exception) {
      std::printf("PANDA_IOS_EAGL_RESIGN_ACTIVE_EXCEPTION %s\n", [[exception name] UTF8String]);
      ok = false;
    }
    @try { ok = cancelled_button() && ok; }
    @catch (NSException *exception) {
      std::printf("PANDA_IOS_EAGL_PGBUTTON_EXCEPTION %s\n", [[exception name] UTF8String]);
      ok = false;
    }
    @try { ok = quick_button_tap() && ok; }
    @catch (NSException *exception) {
      std::printf("PANDA_IOS_EAGL_PGBUTTON_QUICK_TAP_EXCEPTION %s\n", [[exception name] UTF8String]);
      ok = false;
    }
    @try { ok = consecutive_button_taps() && ok; }
    @catch (NSException *exception) {
      std::printf("PANDA_IOS_EAGL_CONSECUTIVE_TAPS_EXCEPTION %s\n", [[exception name] UTF8String]);
      ok = false;
    }
    std::printf("PANDA_IOS_EAGL_SYNTHETIC_CANCEL_OK %d\n", ok);
    std::printf("PANDA_IOS_EAGL_SYNTHETIC_MULTITOUCH_OK %d\n", ok);
    return ok ? 0 : 2;
  }
}
