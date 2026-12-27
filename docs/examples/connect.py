import os
import socket
from contextlib import contextmanager

from prereqs import check
check('python')

from cassandra import ConsistencyLevel, InvalidRequest
from cassandra.cluster import Cluster, ExecutionProfile, EXEC_PROFILE_DEFAULT, NoHostAvailable, UnresolvableContactPoints
from cassandra.policies import DCAwareRoundRobinPolicy
from cassandra.protocol import ConfigurationException


@contextmanager
def cluster():
    contacts = os.getenv('CASSANDRA_CONTACT_POINTS', '127.0.0.1:9042')
    dc = os.getenv('CASSANDRA_LOCAL_DC', 'datacenter1')
    endpoints = [point.strip().rsplit(':', 1) for point in contacts.split(',')]
    profile = ExecutionProfile(load_balancing_policy=DCAwareRoundRobinPolicy(local_dc=dc),
                               consistency_level=ConsistencyLevel.LOCAL_QUORUM)
    # Disable Nagle's algorithm so requests over 4 KiB do not stall on delayed ACKs.
    sockopts = [(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)]
    try:
        with Cluster([(host, int(port)) for host, port in endpoints], protocol_version=5,
                     execution_profiles={EXEC_PROFILE_DEFAULT: profile}, sockopts=sockopts) as client:
            yield client
    except (NoHostAvailable, UnresolvableContactPoints):
        raise SystemExit(f'No usable Cassandra node at {contacts}. Check CASSANDRA_CONTACT_POINTS, '
                         f'CASSANDRA_LOCAL_DC ({dc}) and ./examples status.') from None
    except (InvalidRequest, ConfigurationException) as error:
        if 'named_partitions' in str(error) or 'without clustering columns' in str(error):
            raise SystemExit('For tenant shelves set -Dcassandra.index.json.named_partitions=true '
                             'on every node. ' + str(error)) from None
        if 'JsonIndex' in str(error):
            raise SystemExit('This server needs a build with the JSON index. See the cluster setup. '
                             + str(error)) from None
        raise SystemExit(f'Cassandra rejected the request. Check the JSON index build and run '
                         f'python3 load.py from the examples directory. {error}') from None
