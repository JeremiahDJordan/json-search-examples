import java.net.InetSocketAddress;
import java.util.Map;

import com.datastax.oss.driver.api.core.AllNodesFailedException;
import com.datastax.oss.driver.api.core.ConsistencyLevel;
import com.datastax.oss.driver.api.core.DriverException;
import com.datastax.oss.driver.api.core.CqlSession;
import com.datastax.oss.driver.api.core.CqlSessionBuilder;
import com.datastax.oss.driver.api.core.cql.BoundStatement;
import com.datastax.oss.driver.api.core.cql.PreparedStatement;
import com.datastax.oss.driver.api.core.cql.Row;
import com.fasterxml.jackson.databind.ObjectMapper;

public class Books
{
    public static void main(String[] args) throws Exception
    {
        Map<String, String> env = System.getenv();
        String contacts = env.getOrDefault("CASSANDRA_CONTACT_POINTS", "127.0.0.1:9042");
        String dc = env.getOrDefault("CASSANDRA_LOCAL_DC", "datacenter1");
        CqlSessionBuilder builder = CqlSession.builder().withLocalDatacenter(dc);
        for (String point : contacts.split(","))
        {
            String[] pair = point.trim().split(":");
            builder.addContactPoint(new InetSocketAddress(pair[0], Integer.parseInt(pair[1])));
        }
        try (CqlSession session = builder.build())
        {
            PreparedStatement query = session.prepare(
                "SELECT id FROM guide.books WHERE expr(by_book, ?) LIMIT 5");
            String tag = args.length == 0 ? "walk" : args[0];
            String expression = new ObjectMapper().writeValueAsString(
                Map.of("filter", Map.of("tags", tag), "sort", Map.of("price", 1)));
            BoundStatement statement = query.bind(expression).setPageSize(2)
                                           .setConsistencyLevel(ConsistencyLevel.LOCAL_QUORUM);
            for (Row row : ReadRetry.run(() -> session.execute(statement).all()))
                System.out.println(row.getInt("id"));
        }
        catch (DriverException error)
        {
            String message = error instanceof AllNodesFailedException
                          ? "No usable Cassandra node. Check CASSANDRA_CONTACT_POINTS and CASSANDRA_LOCAL_DC."
                          : "Check that the server supports JSON search and run python3 load.py. " + error.getMessage();
            System.err.println(message);
            System.exit(1);
        }
    }
}
