try {
  require.resolve('cassandra-driver');
} catch {
  console.error('Missing Node.js driver. In the examples directory run npm ci --ignore-scripts');
  process.exit(1);
}
const { Client, types, errors } = require('cassandra-driver');
const retryRead = require('./retry');

async function books(tag) {
  if (typeof tag !== 'string') throw new TypeError('Expected a tag string');
  const points = process.env.CASSANDRA_CONTACT_POINTS || '127.0.0.1:9042';
  const client = new Client({
    contactPoints: points.split(',').map(point => point.trim()),
    localDataCenter: process.env.CASSANDRA_LOCAL_DC || 'datacenter1'
  });
  try {
    const query = 'SELECT id FROM guide.books WHERE expr(by_book, ?) LIMIT 5';
    const expression = JSON.stringify({ filter: { tags: tag }, sort: { price: 1 } });
    const options = { prepare: true, fetchSize: 2, consistency: types.consistencies.localQuorum };
    const ids = await retryRead(async () => {
      const rows = await client.execute(query, [expression], options);
      const pageIds = [];
      for await (const row of rows) pageIds.push(row.id);
      return pageIds;
    });
    for (const id of ids) console.log(id);
  } finally {
    await client.shutdown();
  }
}

books(process.argv[2] ?? 'walk').catch(error => {
  if (error instanceof errors.NoHostAvailableError) {
    console.error('No usable Cassandra node. Check CASSANDRA_CONTACT_POINTS and CASSANDRA_LOCAL_DC.');
  } else {
    console.error('Check that the server supports JSON search and run python3 load.py.', error.message);
  }
  process.exitCode = 1;
});
