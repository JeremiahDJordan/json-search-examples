import java.util.List;
import java.util.Map;
import java.util.concurrent.ThreadLocalRandom;
import java.util.function.Supplier;

import com.datastax.oss.driver.api.core.AllNodesFailedException;
import com.datastax.oss.driver.api.core.DriverException;
import com.datastax.oss.driver.api.core.servererrors.OverloadedException;
import com.datastax.oss.driver.api.core.servererrors.ReadFailureException;

final class ReadRetry
{
    private static boolean busy(Throwable error)
    {
        if (error instanceof AllNodesFailedException failed)
        {
            if (failed.getAllErrors().isEmpty())
                return false;
            for (List<Throwable> causes : failed.getAllErrors().values())
            {
                if (causes.isEmpty())
                    return false;
                for (Throwable cause : causes)
                    if (!busy(cause))
                        return false;
            }
            return true;
        }
        if (error instanceof ReadFailureException failed)
        {
            Map<?, Integer> reasons = failed.getReasonMap();
            if (reasons == null || reasons.isEmpty())
                return false;
            for (int reason : reasons.values())
                if (reason != 506)
                    return false;
            return true;
        }
        return error instanceof OverloadedException;
    }

    static <T> T run(Supplier<T> read) throws InterruptedException
    {
        for (int attempt = 0; ; attempt++)
        {
            try
            {
                return read.get();
            }
            catch (DriverException error)
            {
                if (attempt >= 2 || !busy(error))
                    throw error;
                Thread.sleep(ThreadLocalRandom.current().nextLong(50, 101) << attempt);
            }
        }
    }
}
