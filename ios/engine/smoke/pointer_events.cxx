#include "inputDevice.h"
#include <cstdio>

class Probe : public InputDevice {
public:
  Probe() : InputDevice("probe", DeviceClass::touch) {}
  using InputDevice::add_pointer;

  void begin(int id) {
    LightMutexHolder holder(_lock);
    update_pointer(id, 10, 20, 1, PointerPhase::began);
  }

  void end(int id) {
    LightMutexHolder holder(_lock);
    // Match EAGL's phase assignment before remove_pointer changes pressure.
    get_pointer(id).set_phase(PointerPhase::ended);
    remove_pointer(id);
  }
};

int main() {
  Probe device;
  bool initial = device.add_pointer(PointerType::finger, 3, false).get_primary();
  device.end(3);
  bool reused = device.add_pointer(PointerType::finger, 3, true).get_primary();
  device.end(3);
  bool reused_secondary = device.add_pointer(PointerType::finger, 3, false).get_primary();
  device.end(3);

  device.enable_pointer_events();
  device.add_pointer(PointerType::finger, 17, true);
  device.begin(17);
  device.end(17);
  PT(PointerEventList) events = device.get_pointer_events();
  std::printf("PANDA_IOS_POINTER_EVENT_COUNT %zu\n", events->get_num_events());
  for (int i = 0; i < events->get_num_events(); ++i) {
    const PointerData &data = events->get_event(i)._data;
    std::printf("PANDA_IOS_POINTER_EVENT primary=%d phase=%d pressure=%g\n",
                data.get_primary(), static_cast<int>(data.get_phase()), data.get_pressure());
  }
  bool sequence_ok = events->get_num_events() == 2 &&
    events->get_event(0)._data.get_primary() &&
    events->get_event(0)._data.get_phase() == PointerPhase::began &&
    events->get_event(0)._data.get_pressure() == 1 &&
    events->get_event(1)._data.get_primary() &&
    events->get_event(1)._data.get_phase() == PointerPhase::ended &&
    events->get_event(1)._data.get_pressure() == 0;
  std::printf("PANDA_IOS_POINTER_REUSE initial_primary=%d reused_as_primary=%d reused_as_secondary=%d\n",
              initial, reused, reused_secondary);
  std::printf("PANDA_IOS_POINTER_EVENTS begin_end_ok=%d\n", sequence_ok);
  return !initial && reused && !reused_secondary && sequence_ok ? 0 : 2;
}
