import traceback
import builtins
import os
import argparse

from panda3d.core import *
from direct.showbase import PythonUtil

parser = argparse.ArgumentParser()
parser.add_argument('--base-channel', help='The base channel that the server may use.')
parser.add_argument('--max-channels', help='The number of channels the server may use.')
parser.add_argument('--stateserver', help="The control channel of this AI's designated State Server.")
parser.add_argument('--district-name', help="What this AI Server's district will be named.")
parser.add_argument('--shard-type', type=int, choices=(1, 2, 3),
    help='The district type: 1 main, 2 low-latency, 3 welcome.')
parser.add_argument('--astron-ip', help="The IP address of the Astron Message Director to connect to.")
parser.add_argument('--eventlogger-ip', help="The IP address of the Astron Event Logger to log to.")
parser.add_argument('config', nargs='*', default=['config/general.prc', 'config/dev.prc',
    'config/server.prc'], help="PRC file(s) to load.")

args = parser.parse_args()

for prc in args.config:
    if not os.path.exists(prc):
        print(':ServiceStart(warning): Failed to locate prc %s!' % prc)
        continue
    loadPrcFile(prc)

if os.path.exists('config/personal.prc'):
    loadPrcFile('config/personal.prc')

personal_config = os.environ.get('POC_PERSONAL_CONFIG')
if personal_config and os.path.isfile(personal_config):
    loadPrcFile(personal_config)

localconfig = ''
if args.base_channel: localconfig += 'air-base-channel %s\n' % args.base_channel
if args.max_channels: localconfig += 'air-channel-allocation %s\n' % args.max_channels
if args.stateserver: localconfig += 'air-stateserver %s\n' % args.stateserver
if args.district_name: localconfig += 'district-name %s\n' % args.district_name
if args.shard_type is not None: localconfig += 'shard-type %s\n' % args.shard_type
if args.astron_ip: localconfig += 'air-connect %s\n' % args.astron_ip
if args.eventlogger_ip: localconfig += 'eventlog-host %s\n' % args.eventlogger_ip
loadPrcFileData('Command-line', localconfig)

class game:
    name = 'pirates'
    process = 'server'

builtins.game = game

from otp.ai.AIBaseGlobal import *

from pirates.ai.PiratesAIRepository import PiratesAIRepository
base.air = PiratesAIRepository(
    ConfigVariableInt('air-base-channel', 401000000).value,
    ConfigVariableInt('air-stateserver', 10000).value,
    ConfigVariableString('district-name', 'Devhaven').value)

host = ConfigVariableString('air-connect', '127.0.0.1').value
port = 7199
if ':' in host:
    host, port = host.split(':', 1)
    port = int(port)

base.air.connect(host, port)

try:
    base.run()
except SystemExit:
    raise
except Exception as e:
    if base.air:
        base.air.logException(e)
