#include "eaglGraphicsWindow.h"
#include "mouseAndKeyboard.h"
#include "mouseButton.h"
#include "dataNodeTransmit.h"
#include <cstdio>

// These are ordinary NSObject stand-ins, NOT real or injected UIKit touches.
@interface SyntheticTouch : NSObject
- (CGPoint)locationInView:(UIView *)view;
@end
@implementation SyntheticTouch
- (CGPoint)locationInView:(UIView *)view {
  return CGPointMake(10, 20);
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
    _input->enable_pointer_events();
  }

  int begin(SyntheticTouch *touch) {
    NSNumber *next = [_touchIDPool anyObject];
    touches_began(touches(touch));
    return next == nil ? -1 : [next intValue];
  }

  bool primary_is(SyntheticTouch *touch) const {
    return _primary_touch == (UITouch *)touch;
  }
  size_t free_ids() const { return [_touchIDPool count]; }
  GraphicsWindowInputDevice *input() const { return _input; }
};

struct Frame {
  int down = 0;
  int up = 0;
  int pointer_count = 0;
  bool ended = false;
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
        if (result.pointer_count == 1) {
          const PointerData &pointer = events->get_event(0)._data;
          result.ended = pointer.get_phase() == PointerPhase::ended &&
                         pointer.get_pressure() == 0;
        }
      }
    }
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
    released.ended && window->primary_is(nil) && window->free_ids() == 4;
  std::printf("PANDA_IOS_EAGL_PRIMARY_CANCEL id=%d down=%d up=%d ended=%d clean=%d\n",
              id, pressed.down, released.up, released.ended, clean);

  window->touches_cancelled(touches(touch));
  window->touches_ended(touches(touch));
  window->touches_moved(touches(touch));
  Frame duplicate = mouse.frame();
  bool ignored = duplicate.pointer_count == 0 && duplicate.up == 0 &&
                 window->free_ids() == 4;
  window->begin(touch);
  Frame recovered = mouse.frame();
  bool primary_recovered = recovered.down == 1 && window->primary_is(touch);
  window->touches_ended(touches(touch));
  Frame normal_release = mouse.frame();
  bool normal_ok = normal_release.up == 1 && normal_release.ended &&
                   window->primary_is(nil) && window->free_ids() == 4;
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
                   ignored.pointer_count == 0 && ignored.up == 0;
  NSSet<UITouch *> *all = (NSSet<UITouch *> *)[NSSet setWithArray:active];
  window->touches_cancelled(all);
  Frame released = mouse.frame();
  bool all_released = window->free_ids() == 5 && window->primary_is(nil) &&
                      released.up == 1;
  window->touches_cancelled(all);
  window->touches_ended(all);
  Frame duplicate = mouse.frame();
  bool idempotent = window->free_ids() == 5 && duplicate.pointer_count == 0 &&
                    duplicate.up == 0;
  std::printf("PANDA_IOS_EAGL_POOL exhausted_ignored=%d all_released=%d duplicate_ignored=%d\n",
              untouched, all_released, idempotent);
  return untouched && all_released && idempotent;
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
    std::printf("PANDA_IOS_EAGL_SYNTHETIC_CANCEL_OK %d\n", ok);
    return ok ? 0 : 2;
  }
}
