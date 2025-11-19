from apscheduler.schedulers.background import BackgroundScheduler
from llm.aggregator_tools.aggregator import read_jsonls_files, aggregate_llm_calls, clear_logs
from adapters.sheetsAdapter import SheetsAdapter
import logging
from llm.alert_reporter import BudgetAlert
from datetime import datetime, timedelta
from settings import settings

BUDGET_MAX = settings.BUDGET_MAX

class AggSсheduler:
    def __init__(self, interval_minutes = 5):
        self.scheduler = BackgroundScheduler()
        self.interval_minutes = interval_minutes
        self.sheets_adapter = SheetsAdapter() 
        self.budget_alert = BudgetAlert(budget=BUDGET_MAX)
        
        self.logger = logging.getLogger(__name__)
        self._setup_scheduler()
        
        self.logger.info(f"LLM COST AggScheduler started with interval {interval_minutes} minutes")
    
    def _setup_scheduler(self) -> None:
        """Настройка планировщика задач"""
        try:
            self.scheduler.add_job(
                self._n_minutes_aggregate,
                'interval',
                minutes=self.interval_minutes,
                id='n_minutes_aggregate',
                next_run_time=datetime.now()  # Запустить сразу при старте
            )
            self.scheduler.add_job(
                self._daily_aggregate,
                'interval',
                days=1,
                id='daily_aggregate',
                next_run_time=self._get_next_midnight()
            )
            self.scheduler.start()
        except Exception as e:
            self.logger.error(f"Failed to setup scheduler: {e}")
            raise
    
    def _get_next_midnight(self) -> datetime:
        """Возвращает следующую полночь"""
        now = datetime.now()
        return datetime(now.year, now.month, now.day) + timedelta(days=1)
    
    def _process_aggregation(self, is_daily: bool = False) -> None:
        """
        Общая логика агрегации данных
        
        Args:
            is_daily: Флаг дневной агрегации (для очистки логов)
        """
        try:
            # Чтение и агрегация данных
            raw_data = read_jsonls_files()
            if not raw_data:
                self.logger.info("No data to aggregate")
                return

            aggregated_data = aggregate_llm_calls(raw_data)
            self.logger.info(f"Successfully aggregated {len(aggregated_data)} LLM models")

            # Проверка бюджета
            budget_exceeded = self.budget_alert.check_budget(aggregated_data)
            if budget_exceeded:
                self.logger.warning("Budget exceeded - alert sent")

            if is_daily:
                # Логирование в Google Sheets
                self.sheets_adapter.log_LLMCosts(aggregated_data)
                self.logger.info("Data logged to Google Sheets")
                
                # Очистка логов только для дневной агрегации
                clear_logs()
                self.logger.info("Daily logs cleared")



        except Exception as e:
            self.logger.error(f"Error in aggregation process: {e}", exc_info=True)

    def _n_minutes_aggregate(self) -> None:
        """Агрегация каждые N минут"""
        self.logger.debug(f"Running {self.interval_minutes}-minute aggregation")
        self._process_aggregation(is_daily=False)

    def _daily_aggregate(self) -> None:
        """Ежедневная агрегация в полночь"""
        self.logger.info("Running daily aggregation")
        self._process_aggregation(is_daily=True)
    
    def get_next_run_times(self) -> dict:
        """Возвращает время следующего запуска задач"""
        try:
            return {
                'n_minutes': self.scheduler.get_job('n_minutes_aggregate').next_run_time,
                'daily': self.scheduler.get_job('daily_aggregate').next_run_time
            }
        except Exception as e:
            self.logger.error(f"Error getting next run times: {e}")
            return {}

    def __del__(self) -> None:
        """Деструктор для остановки планировщика"""
        self.stop()

    