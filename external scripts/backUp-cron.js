// ========== Скрипт для создания бэкапа Google Таблицы ==========
// вручную установлен триггер на 1-2 am 

function createDailyBackup() {
  try {
    // ID исходной таблицы
    var sourceSpreadsheetId = '1tKZwxtMxbxLu_grMwE2Qai_E5QLQjPN7_FVR8u7WCDM';
    
    // Создаем имя для бэкапа с датой
    var date = new Date();
    var backupName = 'BackUp_' + Utilities.formatDate(date, 'GMT+3', 'yyyy-MM-dd_HH-mm');
    
    // Открываем исходную таблицу
    var sourceSpreadsheet = SpreadsheetApp.openById(sourceSpreadsheetId);
    
    // Создаем новую таблицу для бэкапа
    var backupSpreadsheet = SpreadsheetApp.create(backupName);
    
    // Получаем все листы исходной таблицы
    var sheets = sourceSpreadsheet.getSheets();
    
    // Копируем все листы
    sheets.forEach(function(sheet, index) {
      var copiedSheet = sheet.copyTo(backupSpreadsheet);
      
      // Для первого листа заменяем стандартный лист
      if (index === 0) {
        backupSpreadsheet.getSheets()[0].setName(sheet.getName());
        backupSpreadsheet.deleteSheet(copiedSheet);
      }
    });
    
    // Удаляем пустой лист по умолчанию (если он остался и не был заменен)
    try {
      var defaultSheet = backupSpreadsheet.getSheetByName('Sheet1');
      if (defaultSheet) {
        backupSpreadsheet.deleteSheet(defaultSheet);
      }
    } catch (e) {
      Logger.log('Не удалось удалить лист по умолчанию: ' + e.toString());
    }
    
    Logger.log('Бэкап создан: ' + backupSpreadsheet.getUrl());
    
  } catch (error) {
    Logger.log('Ошибка при создании бэкапа: ' + error.toString());
    sendErrorEmail(error);
  }
}

function sendErrorEmail(error) {
  var recipient = 'aibot5560@gmail.com';
  var subject = 'Ошибка бэкапа Google Таблицы';
  var body = 'Произошла ошибка при создании бэкапа: \n\n' + error.toString();
  
  MailApp.sendEmail(recipient, subject, body);
}